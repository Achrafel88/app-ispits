from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash
import csv, hashlib, hmac, io, os
from datetime import timedelta
import pandas as pd
from io import StringIO, BytesIO
from dotenv import load_dotenv

load_dotenv()


def required(name):
    # Stop at startup rather than run with a missing or guessable secret
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value

app = Flask(__name__)
app.secret_key = required('FLASK_SECRET')
ADMIN_USERNAME = required('ADMIN_USERNAME')
ADMIN_PASSWORD_HASH = required('ADMIN_PASSWORD_HASH')
if not ADMIN_PASSWORD_HASH.startswith(('scrypt:', 'pbkdf2:')):
    raise RuntimeError("ADMIN_PASSWORD_HASH must be a hash. Run: python make_env.py")

# Session cookie: HTTPS only, invisible to scripts, not sent by other sites, 30 minutes idle
app.config.update(
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', '1') != '0',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
)
csrf = CSRFProtect(app)

# Configure MySQL
app.config['SQLALCHEMY_DATABASE_URI'] = required('DATABASE_URL')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
migrate = Migrate(app, db)

# ---------------- Model ----------------
class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    firstname = db.Column(db.String(50))
    lastname = db.Column(db.String(50))
    birth = db.Column(db.String(20))
    city = db.Column(db.String(50))
    cin = db.Column(db.String(20))
    cne = db.Column(db.String(20))
    email = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    option = db.Column(db.String(50))

# ---------------- Access control ----------------
# Everything needs an admin session unless it is listed here, so a new route is protected by default.
PUBLIC_ENDPOINTS = {'login', 'static'}


def admin_mark():
    # Tied to the current password: changing it ends every open session
    return hmac.new(app.secret_key.encode(), ADMIN_PASSWORD_HASH.encode(), hashlib.sha256).hexdigest()


def is_admin():
    return hmac.compare_digest(str(session.get('admin', '')), admin_mark())


@app.before_request
def require_admin():
    if request.endpoint in PUBLIC_ENDPOINTS or is_admin():
        return None
    session.clear()
    return redirect(url_for('login'))


@app.after_request
def protect_response(response):
    if request.endpoint != 'static':
        response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.errorhandler(CSRFError)
def csrf_failed(error):
    return 'This form has expired. Go back, reload the page and try again.', 400


# ------------------ Routes ------------------

@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        valid_user = hmac.compare_digest(username.encode(), ADMIN_USERNAME.encode())
        valid_password = check_password_hash(ADMIN_PASSWORD_HASH, password)
        if valid_user and valid_password:
            session.clear()
            session.permanent = True
            session['admin'] = admin_mark()
            flash("welcome", "success")  
            return redirect(url_for('dashboard'))
        else:
            flash("Invalid credentials", "danger")  
    return render_template('login.html')


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


@app.route('/dashboard')
def dashboard():
    search_first = request.args.get('firstname', '')
    search_last = request.args.get('lastname', '')
    search_option = request.args.get('option', '')

    query = Student.query
    if search_first:
        query = query.filter(Student.firstname.like(f"%{search_first}%"))
    if search_last:
        query = query.filter(Student.lastname.like(f"%{search_last}%"))
    if search_option:
        query = query.filter(Student.option.like(f"%{search_option}%"))

    students = query.all()
    return render_template('dashboard.html', students=students)


@app.route('/add', methods=['GET', 'POST'])
def add_student():
    if request.method == 'POST':
        firstname = request.form['firstname']
        lastname = request.form['lastname']
        cne = request.form['cne']  # ghadi nkhdmo uniqueness f CNE

        # Check if student exists already
        existing_student = Student.query.filter_by(cne=cne).first()
        if existing_student:
            flash("Student already exists!", "danger")  # red alert
            return redirect(url_for('add_student'))

        # If not exists, add student
        s = Student(
            firstname=firstname,
            lastname=lastname,
            birth=request.form['birth'],
            city=request.form['city'],
            cin=request.form['cin'],
            cne=cne,
            email=request.form['email'],
            phone=request.form['phone'],
            option=request.form['option']
        )
        db.session.add(s)
        db.session.commit()
        flash("Student added successfully!", "success")  # green alert
        return redirect(url_for('dashboard'))

    return render_template('add.html')



@app.route('/edit/<int:id>', methods=['GET', 'POST'])
def edit_student(id):
    student = db.get_or_404(Student, id)
    if request.method == 'POST':
        student.firstname = request.form['firstname']
        student.lastname = request.form['lastname']
        student.birth = request.form['birth']
        student.city = request.form['city']
        student.cin = request.form['cin']
        student.cne = request.form['cne']
        student.email = request.form['email']
        student.phone = request.form['phone']
        student.option = request.form['option']
        db.session.commit()
        flash("Student updated successfully!", "success")  # green notification
        return redirect(url_for('dashboard'))
    return render_template('edit.html', student=student)


@app.route('/delete/<int:id>', methods=['POST'])
def delete_student(id):
    student = db.get_or_404(Student, id)
    db.session.delete(student)
    db.session.commit()
    flash("Student deleted successfully!", "danger")
    return redirect(url_for('dashboard'))


# ---------------- Export CSV ----------------



# ---------------- Export Excel ----------------
@app.route('/export_excel')
def export_excel():
    search_first = request.args.get('firstname', '')
    search_last = request.args.get('lastname', '')
    search_option = request.args.get('option', '')

    query = Student.query
    if search_first:
        query = query.filter(Student.firstname.like(f"%{search_first}%"))
    if search_last:
        query = query.filter(Student.lastname.like(f"%{search_last}%"))
    if search_option:
        query = query.filter(Student.option.like(f"%{search_option}%"))

    students = query.all()

    data = [{
        
        'First Name': s.firstname,
        'Last Name': s.lastname,
        'Birth': s.birth,
        'City': s.city,
        'CIN': s.cin,
        'CNE': s.cne,
        'Email': s.email,
        'Phone': s.phone,
        'Option': s.option
    } for s in students]

    if not data:
        return "No students to export", 400  # avoid empty DataFrame error

    df = pd.DataFrame(data)

    output = BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        df.to_excel(writer, index=False, sheet_name='Students')
        workbook = writer.book
        worksheet = writer.sheets['Students']

        # Add borders safely
        border_format = workbook.add_format({'border': 1})
        for col_num, col in enumerate(df.columns):
            worksheet.set_column(col_num, col_num, 20, border_format)

    output.seek(0)

    return send_file(
        output,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        as_attachment=True,
        download_name='students.xlsx'
    )


if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')
