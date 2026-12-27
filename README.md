# ExamPrep AI – AI-Powered Personalized Exam Preparation Platform

<p align="center">
  <strong>Learn Smarter. Prepare Better. Achieve More.</strong>
</p>

ExamPrep AI is an intelligent, AI-powered learning platform designed to transform the way students prepare for examinations. It combines Artificial Intelligence, personalized learning, automated assessments, study planning, and performance analytics to provide students with a structured and interactive learning experience.

Developed using **Python, Flask, SQLAlchemy, SQLite, HTML, CSS, JavaScript, and Google Gemini AI**, the platform helps students organize their preparation, resolve academic doubts, evaluate their knowledge, identify learning gaps, and track their academic progress.

---

---

## 🌟 Key Features

### 1. 🔐 User Authentication and Account Management
- Secure student registration and login.
- Password hashing for account security.
- Session management using Flask-Login.
- Protected pages accessible only to authenticated users.
- Logout functionality.

### 2. 👨‍🎓 Student Profile Management
- Create and maintain personalized student profiles.
- Store academic information such as education level, institution, year of study, and stream.
- Specify target examinations and preferred language.
- Add and manage academic subjects.
- Maintain a personalized learning profile.

### 3. 🤖 AI Personal Tutor
- AI-powered academic assistance using Google Gemini AI.
- Ask subject-related questions and resolve academic doubts.
- Receive contextual explanations and learning support.
- Maintain separate chat sessions for different discussions.
- Access previous conversations through chat history.
- Supports English and Hindi responses.

### 4. 📝 AI Quiz Generator
- Generate quizzes automatically using Google Gemini AI.
- Create topic-based multiple-choice questions.
- Customize subject, topic, difficulty level, and language.
- Generate questions with multiple answer options.
- Receive correct answers and explanations.
- Attempt quizzes and submit responses.
- Automatically calculate marks and evaluate answers.
- Review quiz results and explanations after submission.

### 5. 📊 Performance Analytics
- Analyze completed quiz attempts.
- Calculate scores, percentages, and average performance.
- View subject-wise and topic-wise performance.
- Identify stronger and weaker learning areas.
- Review previous quiz performance.
- Receive performance-based learning recommendations.

### 6. 🎯 Skill Gap Analysis
- Identify topics where additional practice is required.
- Understand strengths and weaknesses through quiz performance.
- Highlight areas that need improvement.
- Use performance insights to guide future preparation.

### 7. 📅 Smart Study Planner
- Generate personalized study plans with AI assistance.
- Organize preparation into subjects and topics.
- Schedule daily study tasks.
- Set preferred study times and task durations.
- Assign task priorities.
- Track task completion.
- Monitor overall study plan progress.
- Delete completed or unnecessary tasks and study plans.

### 8. 📈 Progress Dashboard
- View an overview of academic progress.
- Monitor completed quizzes and study tasks.
- Track average quiz performance.
- Visualize learning progress through charts.
- Analyze study activity and completion statistics.
- Get a consolidated view of learning activities.

### 9. 💼 Career Guidance
- Explore academic and career-related guidance.
- Get assistance in understanding potential career directions.
- Support academic decision-making and future planning.

### 10. 🏠 Personalized Student Dashboard
- View a personalized welcome section.
- Access important learning statistics.
- Navigate to different learning modules.
- Get quick access to quizzes, AI tutoring, and study planning.
- View an overview of learning activities.

---

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Backend Framework | Flask |
| Frontend | HTML5, CSS3, JavaScript |
| Database | SQLite |
| ORM | SQLAlchemy |
| Authentication | Flask-Login |
| AI Integration | Google Gemini AI |
| Data Visualization | Chart.js |
| Template Engine | Jinja2 |
| Environment Configuration | Python dotenv |
| Version Control | Git and GitHub |

---

## 🔄 Application Workflow

1. **Registration and Login:** Students create an account and securely access the platform.
2. **Profile Setup:** Students enter their academic information, subjects, and learning preferences.
3. **Learning Assistance:** Students interact with the AI Personal Tutor to resolve doubts.
4. **Knowledge Assessment:** Students generate and attempt AI-powered quizzes.
5. **Performance Evaluation:** The platform evaluates quiz responses and calculates scores.
6. **Learning Gap Identification:** Performance insights help students identify topics requiring improvement.
7. **Study Planning:** Students create structured study plans and manage daily tasks.
8. **Progress Monitoring:** Students use analytics and dashboards to monitor their preparation.

---

## 🗄️ Database Design

ExamPrep AI uses **SQLite** for persistent data storage and **SQLAlchemy ORM** for database operations.

The database manages the following major entities:

| Model | Purpose |
|---|---|
| User | Stores student account information |
| StudentProfile | Stores academic and personal learning details |
| Subject | Manages student subjects |
| ChatSession | Stores AI tutor conversation sessions |
| ChatMessage | Stores individual chat messages |
| Quiz | Stores quiz information and results |
| QuizQuestion | Stores generated quiz questions |
| QuizAnswer | Stores submitted quiz responses |
| StudyPlan | Stores personalized study plans |
| StudyTask | Stores scheduled study activities |

The database uses relationships between models to organize student information, quizzes, conversations, and study activities.

---

## 📂 Project Structure

```text
ExamPrep-AI/
│
├── app.py
├── config.py
├── extensions.py
├── models.py
├── requirements.txt
│
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── login.html
│   ├── register.html
│   ├── dashboard.html
│   ├── profile.html
│   ├── edit_profile.html
│   ├── ai_tutor.html
│   ├── quizzes.html
│   ├── create_quiz.html
│   ├── take_quiz.html
│   ├── quiz_result.html
│   ├── performance.html
│   ├── study_planner.html
│   └── progress_dashboard.html
│
├── static/
│   ├── css/
│   │   └── style.css
│   ├── js/
│   └── images/
│
├── instance/
│   └── examprep.db
│
├── .env
├── .gitignore
└── README.md
```

---

## ⚙️ Installation and Setup

Follow these steps to run ExamPrep AI locally.

### Prerequisites

Ensure you have installed:

- Python 3.10 or later (use a version compatible with your dependencies).
- Git.
- Visual Studio Code or another code editor.
- A Google Gemini API key.

### Step 1: Clone the Repository

```bash
git clone <your-repository-url>
```

### Step 2: Navigate to the Project Directory

```bash
cd ExamPrep-AI
```

### Step 3: Create a Virtual Environment

```bash
python -m venv venv
```

### Step 4: Activate the Virtual Environment

For Windows:

```bash
venv\Scripts\activate
```

### Step 5: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 6: Configure Environment Variables

Create a `.env` file in the project root directory.

Add the following configuration:

```env
SECRET_KEY=your_secret_key
DATABASE_URL=sqlite:///examprep.db
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=your_gemini_model
GEMINI_FALLBACK_MODEL=your_fallback_model
```

Replace the placeholder values with your actual credentials and supported model names.

`DATABASE_URL` is optional for local development. If it is omitted, the
application uses the local SQLite database at `instance/examprep.db`. On
Vercel, set `DATABASE_URL` to a managed PostgreSQL connection string for
persistent data. The application accepts both `postgres://` and
`postgresql://` URLs and normalizes them for SQLAlchemy.

For Vercel, configure `SECRET_KEY`, `DATABASE_URL`, `GEMINI_API_KEY`,
`GEMINI_MODEL`, and `GEMINI_FALLBACK_MODEL` in the project environment.
Do not commit `.env` or any credentials.

### Step 7: Run the Application

```bash
python app.py
```

### Step 8: Open the Application

Visit the following address in your browser:

```text
http://127.0.0.1:5000/
```

Register an account and start exploring ExamPrep AI.

---

## 🔒 Security and Data Management

- Passwords are stored using password hashing.
- Flask-Login manages authentication and protected routes.
- Environment variables are used to configure sensitive credentials.
- SQLAlchemy manages database interactions.
- Student-specific records are associated with authenticated user accounts.

**Important:** Never upload API keys, secret credentials, or private database records to a public repository.

---

## 🚀 Future Enhancements

- Adaptive learning paths based on individual performance.
- Advanced AI-powered recommendations.
- More detailed learning analytics and visualizations.
- Personalized revision and practice suggestions.
- Additional examination categories and question formats.
- Integration with external educational resources.
- Enhanced career guidance and skill recommendations.

---

## 🎯 Project Objective

The objective of ExamPrep AI is to make examination preparation more organized, interactive, and personalized by bringing AI-powered tutoring, automated assessments, structured study planning, and performance monitoring together in one platform.

## 👩‍💻 Project Information

**Project Name:** ExamPrep AI - AI-Powered Educational Technology Platform  
**Team Name:** prachiphatak19
**Team Members:** Prachi Phatak, Purnashish Atroliya
**Development Context:** Hackathon Project  
**Domain:** Artificial Intelligence | Education Technology | Web Development

---

<p align="center">
  <strong>ExamPrep AI – Transforming the Way Students Learn and Prepare!</strong>
</p>
