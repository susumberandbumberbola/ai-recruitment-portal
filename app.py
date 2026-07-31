from groq import Groq
from dotenv import load_dotenv
import os
import json

from flask_migrate import Migrate
from flask import Flask, render_template, request, redirect,session, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from flask_mail import Mail, Message
from PyPDF2 import PdfReader
app = Flask(__name__)

load_dotenv()
client = Groq(
    api_key=os.getenv("GROQ_API_KEY")
)

app.secret_key = "my_secret_key"

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///recruitment.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

UPLOAD_FOLDER = 'uploads'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = os.getenv("MAIL_USERNAME")
app.config['MAIL_PASSWORD'] = os.getenv("MAIL_PASSWORD")
app.config['MAIL_DEFAULT_SENDER'] = os.getenv("MAIL_USERNAME")

db = SQLAlchemy(app)
migrate = Migrate(app, db)
mail = Mail(app)
class Candidate(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100))
    resume_file = db.Column(db.String(200))
    job_role = db.Column(db.String(100))   # IMPORTANT
    score = db.Column(db.Integer)
    status = db.Column(db.String(50))
    skills = db.Column(db.Text)
    missing_skills = db.Column(db.Text)
    strengths = db.Column(db.Text)
    ai_feedback = db.Column(db.Text)
    

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    email = db.Column(db.String(100), unique=True)
    username = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(100))

def extract_resume_text(path):
    reader = PdfReader(path)
    text = ""

    for page in reader.pages:
        extracted = page.extract_text()
        if extracted:
            text += extracted

    return text

def analyze_resume(resume_text, job_role):

    prompt = f"""
You are an AI recruitment assistant for a Campus Recruitment Portal.

Analyze this resume for the given job role and also evaluate the candidate's overall readiness for campus placements.

Job Role:
{job_role}

Resume:
{resume_text}

Return ONLY valid JSON. Do not add any explanation outside the JSON.

Format:

{{
    "score": 0,
    "placement_readiness": 0,
    "readiness_level": "",
    "skills": [],
    "missing_skills": [],
    "strengths": [],
    "placement_roadmap": [],
    "suggestions": []
}}

Rules:

- score should be a number between 0 and 100 representing the resume's match with the given job role.

- placement_readiness should be a number between 0 and 100 representing the candidate's overall readiness for campus placements.

- readiness_level must be one of:
  - "Placement Ready"
  - "Almost Ready"
  - "Needs Improvement"
  - "Early Preparation Needed"

- skills should contain the important skills found in the resume.

- missing_skills should contain skills required for the given job role but missing from the resume.

- strengths should contain the candidate's strongest qualities.

- placement_roadmap should contain exactly 5 short, practical steps that the candidate can follow to improve placement readiness.

- suggestions should contain resume improvement advice.
"""

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ],
        temperature=0.3
    )

    response_text = (
        response.choices[0]
        .message.content
        .replace("```json", "")
        .replace("```", "")
        .strip()
    )

    try:
        return json.loads(response_text)

    except json.JSONDecodeError:
        return {
            "score": 0,
            "skills": [],
            "missing_skills": [],
            "strengths": [],
            "suggestions": [
                "AI could not generate a valid response."
            ]
        }

   
@app.route('/')
def home():
    return render_template('index.html')
@app.route('/candidate')
def candidate():
    return render_template('candidate_home.html')

@app.route('/register', methods=['GET', 'POST'])
def register():

    if request.method == 'POST':

        name = request.form['name']
        email = request.form['email']
        username = request.form['username']
        password = request.form['password']
        confirm_password = request.form['confirm_password']

        if password != confirm_password:
            return "Passwords do not match"

        existing_user = User.query.filter_by(username=username).first()

        if existing_user:
            return "Username already exists"

        user = User(
            name=name,
            email=email,
            username=username,
            password=password
        )

        db.session.add(user)
        db.session.commit()

        return redirect('/login')

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':

        username = request.form['username']
        password = request.form['password']

        user = User.query.filter_by(username=username).first()

        if user and user.password == password:

            session["candidate_name"] = user.name
            session["candidate_email"] = user.email

            return redirect('/candidate_dashboard')

        return "Invalid Login"

    return render_template('login.html')

@app.route('/candidate_dashboard')
def candidate_dashboard():

    email = session.get("candidate_email")

    applications = Candidate.query.filter_by(email=email).all()

    total = len(applications)

    shortlisted = sum(
        1 for app in applications
        if app.status == "Shortlisted"
    )

    if applications:
        best_score = max(app.score for app in applications)
    else:
        best_score = 0

    return render_template(
        "candidate_dashboard.html",
        name=session.get("candidate_name"),
        total=total,
        shortlisted=shortlisted,
        best_score=best_score
    )

@app.route('/upload', methods=['GET', 'POST'])
def upload_resume():

    if request.method == 'POST':

        name = request.form['name']
        email = request.form['email']
        job_role = request.form['job_role']

        existing_application = Candidate.query.filter_by(
        email=email,
        job_role=job_role
        ).first()

        print("Existing:", existing_application)

        if existing_application:
            return render_template(
                "already_applied.html",
                job_role=job_role
            )

        for file in request.files.getlist('resume'):

            if file.filename == "":
                continue

            filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
            file.save(filepath)

            text = extract_resume_text(filepath)

            analysis = analyze_resume(text, job_role)
            score = analysis["score"]

            new_candidate = Candidate(
                name=name,
                email=email,
                resume_file=file.filename,
                job_role=job_role,
                score=score,
                status="Applied",
                skills=", ".join(analysis["skills"]),
                missing_skills=", ".join(analysis["missing_skills"]),
                ai_feedback=", ".join(analysis["suggestions"])
            )

            db.session.add(new_candidate)
            db.session.commit()
            return render_template('result.html',
            name=name,
            email=email,
            job_role=job_role,
            resume_file=file.filename,
            analysis=analysis)

    return render_template('upload.html')

@app.route('/my_applications')
def my_applications():

    email = session.get("candidate_email")

    applications = Candidate.query.filter_by(
        email=email
    ).all()

    return render_template(
        "my_applications.html",
        applications=applications
    )

@app.route('/resume_insights')
def resume_insights():

    email = session.get("candidate_email")

    applications = Candidate.query.filter_by(
        email=email
    ).all()

    return render_template(
        "resume_insights.html",
        applications=applications
    )

@app.route('/recruiter_home')
def recruiter_home():
    return render_template('recruiter_home.html')

@app.route('/recruiter_register', methods=['GET', 'POST'])
def recruiter_register():
    if request.method == 'POST':
        return redirect('/recruiter_login')
    return render_template('recruiter_register.html')

@app.route('/recruiter_login', methods=['GET', 'POST'])
def recruiter_login():

    if request.method == 'POST':

        username = request.form['username']
        password = request.form['password']

        if username == "recruiter" and password == "recruit123":
            session['recruiter_name'] = username
            return redirect('/dashboard')

        return "Invalid Login"

    return render_template('recruiter_login.html')

@app.route('/dashboard')
def dashboard():

    recruiter_name = session.get('recruiter_name', 'Recruiter')

    return render_template(
        'dashboard.html',
        recruiter_name=recruiter_name
    )

@app.route('/job/<role>')
def job_candidates(role):

    candidates = Candidate.query.filter_by(
        job_role=role
    ).order_by(
        Candidate.score.desc()
    ).all()

    return render_template(
        'recruiter.html',
        candidates=candidates,
        role=role
    )
@app.route('/update_status/<int:id>/<string:new_status>')
def update_status(id, new_status):

    candidate = Candidate.query.get(id)

    if candidate:
        candidate.status = new_status
        db.session.commit()

        return redirect(f'/job/{candidate.job_role}')

    return "Candidate not found"

@app.route('/candidate_analysis/<int:id>')
def candidate_analysis(id):

    candidate = Candidate.query.get_or_404(id)

    return render_template(
        "candidate_analysis.html",
        candidate=candidate
    )

@app.route('/contact_candidate/<int:id>')
def contact_candidate(id):

    candidate = Candidate.query.get(id)

    if not candidate:
        return "Candidate not found"

    msg = Message(
        subject="Congratulations! You Have Been Shortlisted",
        recipients=[candidate.email]
    )

    msg.body = f"""
Dear {candidate.name},

Congratulations!

You have been shortlisted for the position of {candidate.job_role}.

Our recruitment team will contact you regarding the next steps.

Best Regards,
Recruitment Team
"""

    mail.send(msg)

    return render_template(
    "email_sent.html",
    name=candidate.name,
    email=candidate.email,
    job_role=candidate.job_role
    )

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    app.run(debug=True)
