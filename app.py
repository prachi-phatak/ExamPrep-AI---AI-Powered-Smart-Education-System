from google import genai
from google.genai import types
from google.genai.errors import APIError, ServerError

from flask import (
    Flask, render_template, request,
    redirect, url_for, flash
)

from flask_login import (
    login_user, login_required,
    logout_user, current_user
)

from sqlalchemy import text
from datetime import datetime, date, timedelta

from config import Config
from extensions import db, login_manager

from models import (
    User,
    StudentProfile,
    Subject,
    ChatSession,
    ChatMessage,
    Quiz,
    QuizQuestion,
    QuizAnswer,
    StudyPlan,
    StudyTask
)

import json
import os
import re
import shutil
import time


def create_app():

    app = Flask(__name__)
    app.config.from_object(Config)

    if os.getenv("VERCEL") and not os.getenv("DATABASE_URL"):
        bundled_database = os.path.join(
            app.instance_path,
            "examprep.db"
        )
        serverless_database = "/tmp/examprep.db"

        if (
            os.path.exists(bundled_database)
            and not os.path.exists(serverless_database)
        ):
            shutil.copy2(
                bundled_database,
                serverless_database
            )

    db.init_app(app)
    login_manager.init_app(app)

    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to access this page."

    # ==========================================
    # GLOBAL TEMPLATE CONTEXT
    # ==========================================

    @app.context_processor
    def inject_global_template_data():
        return {
            "now": datetime.now()
        }

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    # ==========================================
    # GEMINI AI - RETRY AND FALLBACK FUNCTION
    # ==========================================

    def generate_gemini_response(client, contents, generation_config):

        primary_model = app.config.get("GEMINI_MODEL")
        fallback_model = app.config.get("GEMINI_FALLBACK_MODEL")

        if not primary_model:
            raise ValueError("Primary Gemini model is not configured.")

        models_to_try = [primary_model]

        if fallback_model and fallback_model != primary_model:
            models_to_try.append(fallback_model)

        last_error = None

        for model_name in models_to_try:

            app.logger.info(
                "Trying Gemini model: %s",
                model_name
            )

            for attempt in range(2):

                try:

                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=generation_config
                    )

                    if not response.text:
                        raise ValueError(
                            "Gemini returned an empty response."
                        )

                    app.logger.info(
                        "Gemini generation successful using %s",
                        model_name
                    )

                    return response

                except APIError as error:

                    last_error = error
                    error_code = getattr(
                        error,
                        "code",
                        None
                    )

                    retryable_codes = [
                        429,
                        500,
                        502,
                        503,
                        504
                    ]

                    if error_code not in retryable_codes:
                        raise

                    app.logger.warning(
                        "Gemini model %s returned error %s. Attempt %s.",
                        model_name,
                        error_code,
                        attempt + 1
                    )

                    if attempt == 0:
                        time.sleep(2)

        if last_error:
            raise last_error

        raise RuntimeError(
            "Unable to generate a response using Gemini."
        )

    
    # ==========================================
    # PHASE 8 - STUDENT PROGRESS DASHBOARD
    # ==========================================

    @app.route("/progress-dashboard")
    @login_required
    def progress_dashboard():

        # GET COMPLETED QUIZZES
        completed_quizzes_list = Quiz.query.filter_by(
            user_id=current_user.id,
            status="completed"
        ).order_by(Quiz.completed_at.asc()).all()

        total_quizzes = len(completed_quizzes_list)

        # SCORE CALCULATIONS
        quiz_percentages = []

        for quiz in completed_quizzes_list:
            score = quiz.score or 0
            total_marks = quiz.total_marks or 0

            percentage = (
                (score / total_marks) * 100
                if total_marks > 0 else 0
            )

            quiz_percentages.append(round(percentage, 2))

        average_percentage = (
            round(sum(quiz_percentages) / len(quiz_percentages), 2)
            if quiz_percentages else 0
        )

        highest_percentage = (
            max(quiz_percentages) if quiz_percentages else 0
        )

        lowest_percentage = (
            min(quiz_percentages) if quiz_percentages else 0
        )

        # QUESTION ANSWER CALCULATIONS
        completed_quiz_ids = [
            quiz.id for quiz in completed_quizzes_list
        ]

        quiz_answers = []

        if completed_quiz_ids:
            quiz_answers = QuizAnswer.query.filter(
                QuizAnswer.quiz_id.in_(completed_quiz_ids)
            ).all()

        total_correct = sum(
            1 for answer in quiz_answers if answer.is_correct
        )

        total_attempted = sum(
            quiz.total_questions or 0
            for quiz in completed_quizzes_list
        )

        incorrect_count = max(
            0, total_attempted - total_correct
        )

        accuracy_value = (
            round((total_correct / total_attempted) * 100, 2)
            if total_attempted > 0 else 0
        )

        # QUIZ CHART DATA
        recent_quizzes = completed_quizzes_list[-10:]

        chart_labels = [
            quiz.title or "Quiz"
            for quiz in recent_quizzes
        ]

        chart_percentages = [
            quiz_percentages[
                completed_quizzes_list.index(quiz)
            ]
            for quiz in recent_quizzes
        ]

        chart_scores = [
            quiz.score or 0
            for quiz in recent_quizzes
        ]

        # SUBJECT PERFORMANCE
        subject_data = {}

        for quiz, percentage in zip(
            completed_quizzes_list,
            quiz_percentages
        ):
            subject = quiz.subject or "Uncategorized"

            if subject not in subject_data:
                subject_data[subject] = {
                    "total_percentage": 0,
                    "count": 0
                }

            subject_data[subject]["total_percentage"] += percentage
            subject_data[subject]["count"] += 1

        subjects = []

        for subject_name, data in subject_data.items():
            subject_percentage = round(
                data["total_percentage"] / data["count"], 2
            )

            subjects.append({
                "subject_name": subject_name,
                "percentage": subject_percentage,
                "quiz_count": data["count"]
            })

        bar_labels = [
            subject["subject_name"] for subject in subjects
        ]

        bar_values = [
            subject["percentage"] for subject in subjects
        ]

        # PIE CHART DATA
        pie_labels = ["Correct Answers", "Incorrect Answers"]

        pie_values = [
            total_correct,
            incorrect_count
        ]

        # STUDY TASK CALCULATIONS
        all_tasks = StudyTask.query.join(
            StudyPlan,
            StudyTask.plan_id == StudyPlan.id
        ).filter(
            StudyPlan.user_id == current_user.id
        ).all()

        total_tasks = len(all_tasks)

        completed_tasks = sum(
            1 for task in all_tasks
            if task.status == "completed"
        )

        pending_count = total_tasks - completed_tasks

        task_completion = (
            round((completed_tasks / total_tasks) * 100, 2)
            if total_tasks > 0 else 0
        )

        # RENDER DASHBOARD
        return render_template(
            "progress_dashboard.html",

            total_quizzes=total_quizzes,
            average_percentage=average_percentage,
            highest_percentage=highest_percentage,
            lowest_percentage=lowest_percentage,

            accuracy_value=accuracy_value,
            total_correct=total_correct,
            total_attempted=total_attempted,
            incorrect_count=incorrect_count,

            recent_quizzes=recent_quizzes,
            subjects=subjects,

            chart_labels=chart_labels,
            chart_percentages=chart_percentages,
            chart_scores=chart_scores,

            pie_labels=pie_labels,
            pie_values=pie_values,

            bar_labels=bar_labels,
            bar_values=bar_values,

            completed_tasks=completed_tasks,
            total_tasks=total_tasks,
            pending_count=pending_count,
            task_completion=task_completion
        )


    # ==========================================
    # HOME
    # ==========================================

    @app.route("/")
    def home():
        return render_template(
            "index.html"
        )

    # ==========================================
    # REGISTER
    # ==========================================

    @app.route(
        "/register",
        methods=["GET", "POST"]
    )
    def register():

        if current_user.is_authenticated:
            return redirect(
                url_for("dashboard")
            )

        if request.method == "POST":

            name = request.form.get(
                "name",
                ""
            ).strip()

            email = request.form.get(
                "email",
                ""
            ).strip().lower()

            password = request.form.get(
                "password",
                ""
            )

            confirm_password = request.form.get(
                "confirm_password",
                ""
            )

            if not name or not email or not password:

                flash(
                    "Please fill in all required fields.",
                    "error"
                )

                return redirect(
                    url_for("register")
                )

            if len(name) > 100 or len(email) > 120:

                flash(
                    "Name or email is too long.",
                    "error"
                )

                return redirect(
                    url_for("register")
                )

            if "@" not in email:

                flash(
                    "Please enter a valid email address.",
                    "error"
                )

                return redirect(
                    url_for("register")
                )

            if len(password) < 8:

                flash(
                    "Password must contain at least 8 characters.",
                    "error"
                )

                return redirect(
                    url_for("register")
                )

            if password != confirm_password:

                flash(
                    "Passwords do not match.",
                    "error"
                )

                return redirect(
                    url_for("register")
                )

            existing_user = User.query.filter_by(
                email=email
            ).first()

            if existing_user:

                flash(
                    "Email already registered. Please log in.",
                    "error"
                )

                return redirect(
                    url_for("login")
                )

            new_user = User(
                name=name,
                email=email
            )

            new_user.set_password(password)
            new_user.profile = StudentProfile()

            db.session.add(new_user)
            db.session.commit()

            login_user(new_user)

            flash(
                "Account created successfully!",
                "success"
            )

            return redirect(
                url_for("dashboard")
            )

        return render_template(
            "register.html"
        )

    # ==========================================
    # LOGIN
    # ==========================================

    @app.route(
        "/login",
        methods=["GET", "POST"]
    )
    def login():

        if current_user.is_authenticated:
            return redirect(
                url_for("dashboard")
            )

        if request.method == "POST":

            email = request.form.get(
                "email",
                ""
            ).strip().lower()

            password = request.form.get(
                "password",
                ""
            )

            user = User.query.filter_by(
                email=email
            ).first()

            if user and user.check_password(password):

                login_user(user)

                flash(
                    "Login successful!",
                    "success"
                )

                next_page = request.args.get(
                    "next"
                )

                if (
                    next_page
                    and next_page.startswith("/")
                    and not next_page.startswith("//")
                ):
                    return redirect(
                        next_page
                    )

                return redirect(
                    url_for("dashboard")
                )

            flash(
                "Invalid email or password.",
                "error"
            )

            return redirect(
                url_for("login")
            )

        return render_template(
            "login.html"
        )

    # ==========================================
    # DASHBOARD
    # ==========================================

    @app.route("/dashboard")
    @login_required
    def dashboard():

        learning_tools = 6

        completed_quizzes_list = Quiz.query.filter_by(
            user_id=current_user.id,
            status="completed"
        ).all()

        completed_quizzes = len(
            completed_quizzes_list
        )

        quiz_percentages = []

        for quiz in completed_quizzes_list:

            total_marks = quiz.total_marks or 0
            score = quiz.score or 0

            if total_marks > 0:

                percentage = (
                    score / total_marks
                ) * 100

                quiz_percentages.append(
                    percentage
                )

        average_score = (
            round(
                sum(quiz_percentages)
                / len(quiz_percentages),
                2
            )
            if quiz_percentages
            else 0
        )

        all_tasks = StudyTask.query.join(
            StudyPlan,
            StudyTask.plan_id == StudyPlan.id
        ).filter(
            StudyPlan.user_id == current_user.id
        ).all()

        completed_tasks = sum(
            1
            for task in all_tasks
            if task.status == "completed"
        )

        return render_template(
            "dashboard.html",
            user=current_user,
            learning_tools=learning_tools,
            completed_quizzes=completed_quizzes,
            average_score=average_score,
            completed_tasks=completed_tasks
        )

    # ==========================================
    # LOGOUT
    # ==========================================

    @app.route(
        "/logout",
        methods=["POST"]
    )
    @login_required
    def logout():

        logout_user()

        flash(
            "You have been logged out.",
            "success"
        )

        return redirect(
            url_for("home")
        )

    # ==========================================
    # GET OR CREATE PROFILE
    # ==========================================

    def get_student_profile():

        profile = StudentProfile.query.filter_by(
            user_id=current_user.id
        ).first()

        if profile is None:

            profile = StudentProfile(
                user_id=current_user.id
            )

            db.session.add(profile)
            db.session.commit()

        return profile

    # ==========================================
    # VIEW PROFILE
    # ==========================================

    @app.route("/profile")
    @login_required
    def profile():

        student_profile = get_student_profile()

        return render_template(
            "profile.html",
            user=current_user,
            profile=student_profile
        )

    # ==========================================
    # EDIT PROFILE
    # ==========================================

    @app.route(
        "/edit-profile",
        methods=["GET", "POST"]
    )
    @login_required
    def edit_profile():

        student_profile = get_student_profile()

        if request.method == "POST":

            education_level = request.form.get(
                "education_level",
                ""
            ).strip()

            institution = request.form.get(
                "institution",
                ""
            ).strip()

            year_of_study = request.form.get(
                "year_of_study",
                ""
            ).strip()

            stream = request.form.get(
                "stream",
                ""
            ).strip()

            target_exam = request.form.get(
                "target_exam",
                ""
            ).strip()

            preferred_language = request.form.get(
                "preferred_language",
                ""
            ).strip()

            bio = request.form.get(
                "bio",
                ""
            ).strip()

            if (
                len(institution) > 150
                or len(stream) > 100
                or len(target_exam) > 150
            ):

                flash(
                    "One or more fields exceed the allowed length.",
                    "error"
                )

                return redirect(
                    url_for("edit_profile")
                )

            student_profile.education_level = (
                education_level
            )

            student_profile.institution = (
                institution
            )

            student_profile.year_of_study = (
                year_of_study
            )

            student_profile.stream = (
                stream
            )

            student_profile.target_exam = (
                target_exam
            )

            student_profile.preferred_language = (
                preferred_language
            )

            student_profile.bio = bio

            db.session.commit()

            flash(
                "Profile updated successfully!",
                "success"
            )

            return redirect(
                url_for("profile")
            )

        return render_template(
            "edit_profile.html",
            user=current_user,
            profile=student_profile
        )

    # ==========================================
    # SUBJECTS
    # ==========================================

    @app.route("/subjects")
    @login_required
    def subjects():

        student_profile = get_student_profile()

        return render_template(
            "subjects.html",
            subjects=student_profile.subjects
        )

    # ==========================================
    # ADD SUBJECT
    # ==========================================

    @app.route(
        "/add-subject",
        methods=["POST"]
    )
    @login_required
    def add_subject():

        student_profile = get_student_profile()

        subject_name = request.form.get(
            "subject_name",
            ""
        ).strip()

        if not subject_name:

            flash(
                "Please enter a subject name.",
                "error"
            )

            return redirect(
                url_for("subjects")
            )

        if len(subject_name) > 100:

            flash(
                "Subject name is too long.",
                "error"
            )

            return redirect(
                url_for("subjects")
            )

        existing_subject = Subject.query.filter_by(
            profile_id=student_profile.id,
            subject_name=subject_name
        ).first()

        if existing_subject:

            flash(
                "This subject has already been added.",
                "error"
            )

            return redirect(
                url_for("subjects")
            )

        new_subject = Subject(
            subject_name=subject_name,
            profile_id=student_profile.id
        )

        db.session.add(new_subject)
        db.session.commit()

        flash(
            "Subject added successfully!",
            "success"
        )

        return redirect(
            url_for("subjects")
        )

    # ==========================================
    # DELETE SUBJECT
    # ==========================================

    @app.route(
        "/delete-subject/<int:subject_id>",
        methods=["POST"]
    )
    @login_required
    def delete_subject(subject_id):

        student_profile = get_student_profile()

        subject = Subject.query.filter_by(
            id=subject_id,
            profile_id=student_profile.id
        ).first_or_404()

        db.session.delete(subject)
        db.session.commit()

        flash(
            "Subject deleted successfully!",
            "success"
        )

        return redirect(
            url_for("subjects")
        )

    # ==========================================
    # DATABASE CHECK
    # ==========================================

    @app.route("/db-check")
    def db_check():

        try:

            db.session.execute(
                text("SELECT 1")
            )

            return {
                "status": "success",
                "message": "Database connected successfully!"
            }

        except Exception as e:

            db.session.rollback()

            app.logger.exception(
                "Database connection error"
            )

            return {
                "status": "error",
                "message": str(e)
            }, 500

    # ==========================================
    # PHASE 4 - AI PERSONAL TUTOR
    # ==========================================

    @app.route("/ai-tutor")
    @app.route("/ai-tutor/<int:chat_id>")
    @login_required
    def ai_tutor(chat_id=None):

        chat_sessions = ChatSession.query.filter_by(
            user_id=current_user.id
        ).order_by(
            ChatSession.updated_at.desc()
        ).all()

        active_chat = None

        if chat_id is not None:

            active_chat = ChatSession.query.filter_by(
                id=chat_id,
                user_id=current_user.id
            ).first_or_404()

        elif chat_sessions:

            active_chat = chat_sessions[0]

        return render_template(
            "ai_tutor.html",
            chat_sessions=chat_sessions,
            active_chat=active_chat
        )

    # ==========================================
    # CREATE NEW AI CHAT
    # ==========================================

    @app.route(
        "/ai-tutor/new",
        methods=["POST"]
    )
    @login_required
    def new_ai_chat():

        new_chat = ChatSession(
            user_id=current_user.id,
            title="New Conversation",
            language="English"
        )

        db.session.add(new_chat)
        db.session.commit()

        return redirect(
            url_for(
                "ai_tutor",
                chat_id=new_chat.id
            )
        )

    # ==========================================
    # SEND AI TUTOR MESSAGE
    # ==========================================

    @app.route(
        "/ai-tutor/<int:chat_id>/send",
        methods=["POST"]
    )
    @login_required
    def send_ai_message(chat_id):

        chat = ChatSession.query.filter_by(
            id=chat_id,
            user_id=current_user.id
        ).first_or_404()

        question = request.form.get(
            "message",
            ""
        ).strip()

        language = request.form.get(
            "language",
            "English"
        )

        if not question:

            flash(
                "Please enter your question.",
                "error"
            )

            return redirect(
                url_for(
                    "ai_tutor",
                    chat_id=chat_id
                )
            )

        if len(question) > 3000:

            flash(
                "Your question must be under 3000 characters.",
                "error"
            )

            return redirect(
                url_for(
                    "ai_tutor",
                    chat_id=chat_id
                )
            )

        if language not in [
            "English",
            "Hindi"
        ]:
            language = "English"

        api_key = app.config.get(
            "GEMINI_API_KEY"
        )

        if not api_key:

            flash(
                "Gemini API key is missing. Check your .env file.",
                "error"
            )

            return redirect(
                url_for(
                    "ai_tutor",
                    chat_id=chat_id
                )
            )

        try:

            user_message = ChatMessage(
                chat_session_id=chat.id,
                role="user",
                content=question
            )

            db.session.add(user_message)

            chat.language = language

            if chat.title == "New Conversation":

                chat.title = question[:60]

            chat.updated_at = datetime.utcnow()

            db.session.commit()

            student_profile = StudentProfile.query.filter_by(
                user_id=current_user.id
            ).first()

            student_context = ""

            if student_profile:

                student_subjects = ", ".join(
                    subject.subject_name
                    for subject in student_profile.subjects
                )

                student_context = f"""
Student education level:
{student_profile.education_level or "Not specified"}

Student year:
{student_profile.year_of_study or "Not specified"}

Student stream:
{student_profile.stream or "Not specified"}

Student subjects:
{student_subjects or "Not specified"}
"""

            tutor_instructions = f"""
You are ExamPrep AI, a friendly and patient personal academic tutor.

Your goal is to help students understand academic concepts.

STUDENT INFORMATION:
{student_context}

LANGUAGE:
Respond in {language}.

TEACHING RULES:

1. Explain concepts in beginner-friendly language.
2. Give step-by-step explanations.
3. Use simple examples.
4. Use headings and bullet points when useful.
5. For numerical problems, show calculation steps.
6. For programming questions, explain the logic and provide code.
7. Ask a short follow-up question when it would help learning.
8. Be patient and encouraging.
9. If a question is unclear, ask for clarification.
10. Do not invent facts or pretend to know a student's syllabus.

Keep your response focused on the student's question.
"""

            recent_messages = (
                ChatMessage.query
                .filter_by(
                    chat_session_id=chat.id
                )
                .order_by(
                    ChatMessage.created_at.desc(),
                    ChatMessage.id.desc()
                )
                .limit(12)
                .all()
            )

            recent_messages.reverse()

            gemini_history = []

            for message in recent_messages:

                if message.role == "user":
                    gemini_role = "user"

                elif message.role == "assistant":
                    gemini_role = "model"

                else:
                    continue

                gemini_history.append(
                    types.Content(
                        role=gemini_role,
                        parts=[
                            types.Part.from_text(
                                text=message.content
                            )
                        ]
                    )
                )

            if not gemini_history:

                raise ValueError(
                    "Conversation history is empty."
                )

            client = genai.Client(
                api_key=api_key
            )

            generation_config = types.GenerateContentConfig(
                system_instruction=tutor_instructions,
                temperature=0.7,
                max_output_tokens=1500
            )

            response = generate_gemini_response(
                client=client,
                contents=gemini_history,
                generation_config=generation_config
            )

            answer = response.text

            ai_message = ChatMessage(
                chat_session_id=chat.id,
                role="assistant",
                content=answer
            )

            db.session.add(ai_message)

            chat.updated_at = datetime.utcnow()

            db.session.commit()

            flash(
                "Gemini AI Tutor answered your question!",
                "success"
            )

        except APIError:

            db.session.rollback()

            app.logger.exception(
                "Gemini API error"
            )

            flash(
                "Gemini AI is temporarily unavailable. "
                "Please try again in a few minutes.",
                "error"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "AI Tutor error"
            )

            flash(
                "Something went wrong while generating the answer. "
                "Check the terminal.",
                "error"
            )

        return redirect(
            url_for(
                "ai_tutor",
                chat_id=chat_id
            )
        )

    # ==========================================
    # PHASE 5 - AI QUIZZES
    # ==========================================

    @app.route("/quizzes")
    @login_required
    def quizzes():

        user_quizzes = Quiz.query.filter_by(
            user_id=current_user.id
        ).order_by(
            Quiz.created_at.desc()
        ).all()

        return render_template(
            "quizzes.html",
            quizzes=user_quizzes
        )

    @app.route(
        "/quiz/<int:quiz_id>/delete",
        methods=["POST"]
    )
    @login_required
    def delete_quiz(quiz_id):

        quiz = Quiz.query.filter_by(
            id=quiz_id,
            user_id=current_user.id
        ).first_or_404()

        try:

            db.session.delete(quiz)
            db.session.commit()

            flash(
                "Quiz and its saved questions and answers deleted successfully!",
                "success"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Quiz deletion error"
            )

            flash(
                "Unable to delete this quiz. Please try again.",
                "error"
            )

        return redirect(
            url_for("quizzes")
        )

    # ==========================================
    # CREATE QUIZ
    # ==========================================

    @app.route(
        "/quiz/create",
        methods=["GET", "POST"]
    )
    @login_required
    def create_quiz():

        if request.method == "GET":

            return render_template(
                "create_quiz.html"
            )

        subject = request.form.get(
            "subject",
            ""
        ).strip()

        topic = request.form.get(
            "topic",
            ""
        ).strip()

        difficulty = request.form.get(
            "difficulty",
            "Medium"
        )

        try:

            total_questions = int(
                request.form.get(
                    "total_questions",
                    10
                )
            )

            duration_minutes = int(
                request.form.get(
                    "duration_minutes",
                    15
                )
            )

        except (
            ValueError,
            TypeError
        ):

            flash(
                "Please enter valid quiz settings.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        if not subject or not topic:

            flash(
                "Please enter the subject and topic.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        if len(subject) > 100 or len(topic) > 200:

            flash(
                "Subject or topic is too long.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        if difficulty not in [
            "Easy",
            "Medium",
            "Hard"
        ]:
            difficulty = "Medium"

        if not 1 <= total_questions <= 30:

            flash(
                "Choose between 1 and 30 questions.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        if not 1 <= duration_minutes <= 180:

            flash(
                "Duration must be between 1 and 180 minutes.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        api_key = app.config.get(
            "GEMINI_API_KEY"
        )

        if not api_key:

            flash(
                "Gemini API configuration is missing.",
                "error"
            )

            return redirect(
                url_for("create_quiz")
            )

        prompt = f"""
Generate exactly {total_questions} multiple-choice questions.

Subject: {subject}
Topic: {topic}
Difficulty: {difficulty}

Requirements:

1. Each question must have four options.
2. Only one option must be correct.
3. Include a clear explanation.
4. Questions must be educational and accurate.
5. Do not include duplicate questions.
6. The correct_answer must be one letter:
   A, B, C, or D.

Return ONLY valid JSON:

{{
    "questions": [
        {{
            "question": "Question text",
            "option_a": "Option A",
            "option_b": "Option B",
            "option_c": "Option C",
            "option_d": "Option D",
            "correct_answer": "A",
            "explanation": "Explanation"
        }}
    ]
}}
"""

        try:

            client = genai.Client(
                api_key=api_key
            )

            generation_config = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.5,
                max_output_tokens=8000
            )

            response = generate_gemini_response(
                client=client,
                contents=prompt,
                generation_config=generation_config
            )

            response_text = response.text.strip()

            response_text = re.sub(
                r"^```(?:json)?\s*",
                "",
                response_text,
                flags=re.IGNORECASE
            )

            response_text = re.sub(
                r"\s*```$",
                "",
                response_text
            )

            quiz_data = json.loads(
                response_text
            )

            questions_data = quiz_data.get(
                "questions",
                []
            )

            if not isinstance(
                questions_data,
                list
            ):

                raise ValueError(
                    "AI returned an invalid questions format."
                )

            if len(questions_data) != total_questions:

                raise ValueError(
                    "AI did not generate the requested number of questions."
                )

            validated_questions = []

            for item in questions_data:

                if not isinstance(
                    item,
                    dict
                ):

                    raise ValueError(
                        "Gemini generated an invalid question."
                    )

                question_text = str(
                    item.get(
                        "question",
                        ""
                    )
                ).strip()

                options = [
                    str(
                        item.get(
                            "option_a",
                            ""
                        )
                    ).strip(),

                    str(
                        item.get(
                            "option_b",
                            ""
                        )
                    ).strip(),

                    str(
                        item.get(
                            "option_c",
                            ""
                        )
                    ).strip(),

                    str(
                        item.get(
                            "option_d",
                            ""
                        )
                    ).strip()
                ]

                correct_letter = str(
                    item.get(
                        "correct_answer",
                        ""
                    )
                ).strip().upper()

                explanation = str(
                    item.get(
                        "explanation",
                        ""
                    )
                ).strip()

                if (
                    not question_text
                    or any(
                        not option
                        for option in options
                    )
                    or correct_letter not in [
                        "A",
                        "B",
                        "C",
                        "D"
                    ]
                    or not explanation
                ):

                    raise ValueError(
                        "Gemini generated an invalid question."
                    )

                correct_index = [
                    "A",
                    "B",
                    "C",
                    "D"
                ].index(
                    correct_letter
                )

                correct_answer_text = options[
                    correct_index
                ]

                validated_questions.append({
                    "question_text": question_text,
                    "options": options,
                    "correct_answer": correct_answer_text,
                    "explanation": explanation
                })

            new_quiz = Quiz(
                user_id=current_user.id,
                title=f"{subject} - {topic}",
                subject=subject,
                topic=topic,
                difficulty=difficulty,
                language="English",
                total_questions=total_questions,
                duration_minutes=duration_minutes,
                total_marks=total_questions,
                score=0,
                status="in_progress"
            )

            db.session.add(new_quiz)
            db.session.flush()

            for item in validated_questions:

                question = QuizQuestion(
                    quiz_id=new_quiz.id,
                    question_text=item[
                        "question_text"
                    ],
                    options=item[
                        "options"
                    ],
                    correct_answer=item[
                        "correct_answer"
                    ],
                    explanation=item[
                        "explanation"
                    ],
                    marks=1
                )

                db.session.add(question)

            db.session.commit()

            flash(
                "Your AI quiz has been generated!",
                "success"
            )

            return redirect(
                url_for(
                    "take_quiz",
                    quiz_id=new_quiz.id
                )
            )

        except APIError:

            db.session.rollback()

            app.logger.exception(
                "Gemini quiz generation API error"
            )

            flash(
                "Gemini AI is temporarily unavailable. "
                "Please try again in a few minutes.",
                "error"
            )

        except (
            ValueError,
            json.JSONDecodeError
        ):

            db.session.rollback()

            app.logger.exception(
                "Invalid AI quiz response"
            )

            flash(
                "Could not generate a valid quiz. Please try again.",
                "error"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Quiz generation error"
            )

            flash(
                "Something went wrong while generating your quiz.",
                "error"
            )

        return redirect(
            url_for("create_quiz")
        )

    # ==========================================
    # TAKE QUIZ
    # ==========================================

    @app.route("/quiz/<int:quiz_id>")
    @login_required
    def take_quiz(quiz_id):

        quiz = Quiz.query.filter_by(
            id=quiz_id,
            user_id=current_user.id
        ).first_or_404()

        if quiz.status == "completed":

            return redirect(
                url_for(
                    "quiz_result",
                    quiz_id=quiz.id
                )
            )

        return render_template(
            "take_quiz.html",
            quiz=quiz
        )

    # ==========================================
    # SUBMIT QUIZ
    # ==========================================

    @app.route(
        "/quiz/<int:quiz_id>/submit",
        methods=["POST"]
    )
    @login_required
    def submit_quiz(quiz_id):

        quiz = Quiz.query.filter_by(
            id=quiz_id,
            user_id=current_user.id
        ).first_or_404()

        if quiz.status == "completed":

            flash(
                "This quiz has already been submitted.",
                "info"
            )

            return redirect(
                url_for(
                    "quiz_result",
                    quiz_id=quiz.id
                )
            )

        questions = quiz.questions

        if not questions:

            flash(
                "This quiz has no questions.",
                "error"
            )

            return redirect(
                url_for("quizzes")
            )

        score = 0

        try:

            for question in questions:

                selected_answer = request.form.get(
                    f"answer_{question.id}",
                    ""
                ).strip()

                is_correct = (
                    selected_answer
                    == question.correct_answer
                )

                marks_obtained = (
                    question.marks
                    if is_correct
                    else 0
                )

                if is_correct:
                    score += marks_obtained

                answer = QuizAnswer(
                    quiz_id=quiz.id,
                    question_id=question.id,
                    selected_answer=(
                        selected_answer
                        or None
                    ),
                    is_correct=is_correct,
                    marks_obtained=marks_obtained
                )

                db.session.add(answer)

            quiz.score = score

            quiz.total_marks = sum(
                question.marks
                for question in questions
            )

            quiz.status = "completed"
            quiz.completed_at = datetime.utcnow()

            try:

                quiz.time_taken_seconds = max(
                    0,
                    int(
                        request.form.get(
                            "time_taken",
                            0
                        )
                    )
                )

            except (
                ValueError,
                TypeError
            ):

                quiz.time_taken_seconds = 0

            db.session.commit()

            flash(
                "Quiz submitted successfully!",
                "success"
            )

            return redirect(
                url_for(
                    "quiz_result",
                    quiz_id=quiz.id
                )
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Quiz submission error"
            )

            flash(
                "Unable to submit your quiz. Please try again.",
                "error"
            )

            return redirect(
                url_for(
                    "take_quiz",
                    quiz_id=quiz.id
                )
            )

    # ==========================================
    # QUIZ RESULT
    # ==========================================

    @app.route(
        "/quiz/<int:quiz_id>/result"
    )
    @login_required
    def quiz_result(quiz_id):

        quiz = Quiz.query.filter_by(
            id=quiz_id,
            user_id=current_user.id
        ).first_or_404()

        if quiz.status != "completed":

            flash(
                "Please complete the quiz to view your result.",
                "error"
            )

            return redirect(
                url_for(
                    "take_quiz",
                    quiz_id=quiz.id
                )
            )

        answers = {
            answer.question_id: answer
            for answer in quiz.answers
        }

        total_marks = quiz.total_marks or 0

        percentage = (
            (quiz.score / total_marks) * 100
            if total_marks > 0
            else 0
        )

        return render_template(
            "quiz_result.html",
            quiz=quiz,
            answers=answers,
            score=quiz.score,
            total_marks=total_marks,
            percentage=round(
                percentage,
                2
            )
        )

    # ==========================================
    # PERFORMANCE
    # ==========================================

    @app.route("/performance")
    @login_required
    def performance():

        completed_quizzes = Quiz.query.filter_by(
            user_id=current_user.id,
            status="completed"
        ).order_by(
            Quiz.completed_at.asc()
        ).all()

        total_quizzes = len(
            completed_quizzes
        )

        total_questions = 0
        total_correct = 0
        highest_score = 0

        quiz_percentages = []
        subject_data = {}
        topic_data = {}
        progress_data = []

        for quiz in completed_quizzes:

            quiz_total_marks = (
                quiz.total_marks
                or sum(
                    question.marks or 1
                    for question in quiz.questions
                )
            )

            quiz_score = quiz.score or 0

            percentage = (
                round(
                    (
                        quiz_score
                        / quiz_total_marks
                    ) * 100,
                    2
                )
                if quiz_total_marks > 0
                else 0
            )

            quiz_percentages.append(
                percentage
            )

            highest_score = max(
                highest_score,
                percentage
            )

            subject = (
                quiz.subject
                or "Uncategorized"
            )

            if subject not in subject_data:

                subject_data[subject] = {
                    "score": 0,
                    "total": 0,
                    "quizzes": 0
                }

            subject_data[subject]["score"] += (
                quiz_score
            )

            subject_data[subject]["total"] += (
                quiz_total_marks
            )

            subject_data[subject]["quizzes"] += 1

            topic = (
                quiz.topic
                or "General"
            )

            if topic not in topic_data:

                topic_data[topic] = {
                    "correct": 0,
                    "attempted": 0,
                    "subject": subject
                }

            for answer in quiz.answers:

                total_questions += 1
                topic_data[topic]["attempted"] += 1

                if answer.is_correct:

                    total_correct += 1
                    topic_data[topic]["correct"] += 1

            progress_data.append({
                "title": quiz.title,
                "date": (
                    quiz.completed_at.strftime(
                        "%d %b %Y"
                    )
                    if quiz.completed_at
                    else "Date unavailable"
                ),
                "percentage": percentage
            })

        average_score = (
            round(
                sum(quiz_percentages)
                / total_quizzes,
                2
            )
            if total_quizzes
            else 0
        )

        accuracy = (
            round(
                (
                    total_correct
                    / total_questions
                ) * 100,
                2
            )
            if total_questions
            else 0
        )

        subject_performance = []

        for subject, data in subject_data.items():

            percentage = (
                round(
                    (
                        data["score"]
                        / data["total"]
                    ) * 100,
                    2
                )
                if data["total"]
                else 0
            )

            subject_performance.append({
                "subject": subject,
                "percentage": percentage,
                "quizzes": data["quizzes"]
            })

        subject_performance.sort(
            key=lambda item: item["percentage"],
            reverse=True
        )

        topic_performance = []

        for topic, data in topic_data.items():

            percentage = (
                round(
                    (
                        data["correct"]
                        / data["attempted"]
                    ) * 100,
                    2
                )
                if data["attempted"]
                else 0
            )

            topic_performance.append({
                "topic": topic,
                "subject": data["subject"],
                "percentage": percentage,
                "correct": data["correct"],
                "attempted": data["attempted"]
            })

        topic_performance.sort(
            key=lambda item: item["percentage"],
            reverse=True
        )

        strong_topics = [
            topic
            for topic in topic_performance
            if topic["percentage"] >= 75
        ]

        weak_topics = [
            topic
            for topic in topic_performance
            if topic["percentage"] < 50
        ]

        recommendations = []

        for topic in sorted(
            topic_performance,
            key=lambda item: item["percentage"]
        ):

            if topic["percentage"] < 50:

                recommendations.append({
                    "title": (
                        "Revise "
                        + topic["topic"]
                    ),
                    "description": (
                        "Your accuracy is "
                        + str(
                            topic["percentage"]
                        )
                        + "%. Revise the fundamentals "
                        "and practise more questions."
                    ),
                    "priority": "High"
                })

            elif topic["percentage"] < 75:

                recommendations.append({
                    "title": (
                        "Practise "
                        + topic["topic"]
                    ),
                    "description": (
                        "Your accuracy is "
                        + str(
                            topic["percentage"]
                        )
                        + "%. Solve additional questions "
                        "to improve."
                    ),
                    "priority": "Medium"
                })

        if not completed_quizzes:

            recommendations.append({
                "title": "Attempt your first quiz",
                "description": (
                    "Complete an AI-generated quiz to start "
                    "tracking your academic performance."
                ),
                "priority": "High"
            })

        return progress_dashboard()


    # ==========================================
    # SKILL GAP ANALYSIS + EXAM READINESS RADAR
    # ==========================================

    @app.route("/skill-gap")
    @login_required
    def skill_gap():

        completed_quizzes = Quiz.query.filter_by(
            user_id=current_user.id,
            status="completed"
        ).order_by(
            Quiz.completed_at.asc()
        ).all()

        total_quizzes = len(completed_quizzes)

        total_questions = 0
        total_correct = 0
        topic_data = {}

        for quiz in completed_quizzes:

            subject = quiz.subject or "Uncategorized"
            topic = quiz.topic or "General"

            if topic not in topic_data:
                topic_data[topic] = {
                    "correct": 0,
                    "attempted": 0,
                    "subject": subject
                }

            for answer in quiz.answers:

                total_questions += 1
                topic_data[topic]["attempted"] += 1

                if answer.is_correct:
                    total_correct += 1
                    topic_data[topic]["correct"] += 1

        accuracy = (
            round(
                (total_correct / total_questions) * 100,
                2
            )
            if total_questions
            else 0
        )

        topic_performance = []

        for topic, data in topic_data.items():

            percentage = (
                round(
                    (data["correct"] / data["attempted"]) * 100,
                    2
                )
                if data["attempted"]
                else 0
            )

            topic_performance.append({
                "topic": topic,
                "subject": data["subject"],
                "percentage": percentage,
                "correct": data["correct"],
                "attempted": data["attempted"]
            })

        topic_performance.sort(
            key=lambda item: item["percentage"],
            reverse=True
        )

        # ------------------------------------------
        # CLEAR STRENGTH / WEAKNESS CLASSIFICATION
        # ------------------------------------------

        strong_topics = [
            topic
            for topic in topic_performance
            if topic["percentage"] >= 75
        ]

        weak_topics = [
            topic
            for topic in topic_performance
            if topic["percentage"] < 75
        ]

        strong_topics.sort(
            key=lambda item: item["percentage"],
            reverse=True
        )

        weak_topics.sort(
            key=lambda item: item["percentage"]
        )

        # Top gaps are the weakest topics first.
        gap_topics = weak_topics[:6]

        priority_gap = None

        if weak_topics:
            first_gap = weak_topics[0]

            if first_gap["percentage"] < 50:
                priority_text = "High priority"
            else:
                priority_text = "Needs practice"

            priority_gap = {
                "topic": first_gap["topic"],
                "subject": first_gap["subject"],
                "percentage": first_gap["percentage"],
                "correct": first_gap["correct"],
                "attempted": first_gap["attempted"],
                "priority": priority_text,
                "action": (
                    "Revise the fundamentals, practise targeted questions "
                    "and retake a quiz on this topic."
                )
            }

        # ------------------------------------------
        # STUDY TASK COMPLETION
        # ------------------------------------------

        all_tasks = StudyTask.query.join(
            StudyPlan,
            StudyTask.plan_id == StudyPlan.id
        ).filter(
            StudyPlan.user_id == current_user.id
        ).all()

        total_tasks = len(all_tasks)

        completed_tasks = sum(
            1
            for task in all_tasks
            if task.status == "completed"
        )

        task_completion = (
            round(
                (completed_tasks / total_tasks) * 100,
                2
            )
            if total_tasks
            else 0
        )

        # ------------------------------------------
        # LEARNER TYPE
        # ------------------------------------------

        if accuracy >= 80 and task_completion >= 70:
            learner_type = "High Performer"
        elif accuracy >= 75 and task_completion < 70:
            learner_type = "Fast Learner"
        elif accuracy < 65 and task_completion >= 70:
            learner_type = "Persistent Improver"
        elif accuracy >= 65:
            learner_type = "Steady Builder"
        else:
            learner_type = "Foundation Builder"

        # ------------------------------------------
        # SKILL DNA
        # ------------------------------------------

        strong_average = (
            round(
                sum(
                    topic["percentage"]
                    for topic in strong_topics
                ) / len(strong_topics),
                2
            )
            if strong_topics
            else accuracy
        )

        consistency_score = (
            task_completion
            if total_tasks
            else accuracy
        )

        exam_dna_score = (
            round(
                (accuracy * 0.7) + (task_completion * 0.3),
                2
            )
            if total_tasks
            else accuracy
        )

        skill_dna = [
            {
                "name": "Concept Understanding",
                "score": accuracy,
                "icon": "🧠",
                "description": "How accurately you understand and answer concepts."
            },
            {
                "name": "Problem Solving",
                "score": accuracy,
                "icon": "🧩",
                "description": "How effectively you apply what you have learned."
            },
            {
                "name": "Technical Skills",
                "score": strong_average,
                "icon": "💻",
                "description": "Strength of the topics where you currently perform well."
            },
            {
                "name": "Consistency",
                "score": consistency_score,
                "icon": "🔥",
                "description": "How consistently you complete your planned study work."
            },
            {
                "name": "Exam Readiness",
                "score": exam_dna_score,
                "icon": "🎯",
                "description": "Your current balance of accuracy and preparation."
            }
        ]

        overall_skill = round(
            sum(item["score"] for item in skill_dna) / len(skill_dna),
            2
        )

        # ------------------------------------------
        # EXAM READINESS RADAR
        # ------------------------------------------

        radar_accuracy = round(
            min(max(accuracy, 0), 100)
        )

        radar_consistency = round(
            min(max(task_completion, 0), 100)
        )

        topic_count = len(topic_performance)

        radar_coverage = round(
            min((topic_count / 10) * 100, 100)
        )

        radar_strength = (
            round(
                (len(strong_topics) / topic_count) * 100
            )
            if topic_count > 0
            else 0
        )

        radar_practice = round(
            min((total_quizzes / 10) * 100, 100)
        )

        readiness_radar = [
            {
                "name": "Quiz Accuracy",
                "score": radar_accuracy,
                "icon": "🎯",
                "description": "How accurately you answer quiz questions."
            },
            {
                "name": "Study Consistency",
                "score": radar_consistency,
                "icon": "🔥",
                "description": "How consistently you complete planned study tasks."
            },
            {
                "name": "Topic Coverage",
                "score": radar_coverage,
                "icon": "📚",
                "description": "How many different topics you have practised."
            },
            {
                "name": "Topic Strength",
                "score": radar_strength,
                "icon": "💪",
                "description": "How many analysed topics are currently strong."
            },
            {
                "name": "Practice Experience",
                "score": radar_practice,
                "icon": "📝",
                "description": "Your quiz practice experience."
            }
        ]

        radar_scores = [
            item["score"]
            for item in readiness_radar
        ]

        readiness_score = (
            round(sum(radar_scores) / len(radar_scores))
            if total_quizzes > 0
            else 0
        )

        if readiness_score >= 85:
            readiness_status = "Exam Ready"
            readiness_icon = "🟢"
            readiness_message = (
                "Your preparation is balanced across the major readiness areas."
            )
        elif readiness_score >= 70:
            readiness_status = "Almost Ready"
            readiness_icon = "🟡"
            readiness_message = (
                "You have a good base, but a few areas still need attention."
            )
        elif readiness_score >= 50:
            readiness_status = "Needs Practice"
            readiness_icon = "🟠"
            readiness_message = (
                "Several readiness areas need improvement before your exam."
            )
        else:
            readiness_status = "Build Your Foundation"
            readiness_icon = "🔴"
            readiness_message = (
                "Build your fundamentals and practise more before attempting the exam."
            )

        # ------------------------------------------
        # BIGGEST READINESS RISK
        # ------------------------------------------

        risk_candidates = [
            {
                "name": "Quiz Accuracy",
                "score": radar_accuracy,
                "reason": "Your quiz accuracy is the clearest signal of how well you currently understand the material."
            },
            {
                "name": "Study Consistency",
                "score": radar_consistency,
                "reason": "Your study-task completion shows how consistently you are following your preparation plan."
            },
            {
                "name": "Topic Coverage",
                "score": radar_coverage,
                "reason": "You need exposure to more topics so your readiness is not based on a narrow part of the syllabus."
            },
            {
                "name": "Topic Strength",
                "score": radar_strength,
                "reason": "A larger share of your analysed topics should reach the strong-performance zone."
            },
            {
                "name": "Practice Experience",
                "score": radar_practice,
                "reason": "More completed quizzes will give you more exam-style practice and a stronger performance signal."
            }
        ]

        biggest_risk = min(
            risk_candidates,
            key=lambda item: item["score"]
        )

        topic_risk = None

        if weak_topics:
            weakest_topic = weak_topics[0]

            topic_risk = {
                "topic": weakest_topic["topic"],
                "subject": weakest_topic["subject"],
                "percentage": weakest_topic["percentage"],
                "reason": (
                    "This is currently your weakest analysed topic, so it should receive focused practice first."
                )
            }

        if priority_gap:
            next_action = (
                "Start with "
                + priority_gap["topic"]
                + ". Revise the core concepts, solve targeted questions, "
                "then take another quiz to check whether the gap is closing."
            )
        elif total_quizzes < 3:
            next_action = (
                "Complete a few more quizzes across different topics so the AI can build a more reliable skill map."
            )
        elif total_tasks and task_completion < 70:
            next_action = (
                "Follow your study plan more consistently and complete the pending tasks before adding new topics."
            )
        else:
            next_action = (
                "Keep practising mixed-topic quizzes and protect your strongest areas while improving your lowest scores."
            )

        # ------------------------------------------
        # ROADMAP
        # ------------------------------------------

        roadmap_topics = []

        for topic in weak_topics[:4]:
            roadmap_topics.append({
                "topic": topic["topic"],
                "subject": topic["subject"],
                "percentage": topic["percentage"],
                "action": (
                    "Revise the core concepts and solve targeted questions."
                )
            })

        # ------------------------------------------
        # XP / LEVEL
        # ------------------------------------------

        xp = 0

        for quiz in completed_quizzes:

            xp += 5

            quiz_total = len(quiz.answers)
            quiz_correct = sum(
                1
                for answer in quiz.answers
                if answer.is_correct
            )

            xp += quiz_correct

            quiz_percentage = (
                (quiz_correct / quiz_total) * 100
                if quiz_total
                else 0
            )

            if quiz_percentage >= 100:
                xp += 3
            elif quiz_percentage >= 90:
                xp += 2
            elif quiz_percentage >= 80:
                xp += 1

        xp += completed_tasks * 3

        level = (xp // 100) + 1
        current_level_xp = xp % 100
        xp_progress = round(
            (current_level_xp / 100) * 100
        )
        xp_to_next = 100 - current_level_xp

        if current_level_xp == 0:
            xp_progress = 0
            xp_to_next = 100

        # ------------------------------------------
        # TEMPLATE ALIASES
        # These names keep the page compatible with the
        # Exam Readiness Radar template.
        # ------------------------------------------

        exam_readiness_radar_score = readiness_score
        exam_readiness_score = readiness_score
        readiness_radar_score = readiness_score

        risk_level = readiness_status
        risk_reason = (
            topic_risk["reason"]
            if topic_risk
            else biggest_risk["reason"]
        )
        recommended_action = next_action

        weakest_area = (
            topic_risk["topic"]
            if topic_risk
            else biggest_risk["name"]
        )

        weakest_percentage = (
            topic_risk["percentage"]
            if topic_risk
            else biggest_risk["score"]
        )

        return render_template(
            "skill_gap.html",
            total_quizzes=total_quizzes,
            total_questions=total_questions,
            total_correct=total_correct,
            accuracy=accuracy,
            topic_performance=topic_performance,
            strong_topics=strong_topics,
            weak_topics=weak_topics,
            gap_topics=gap_topics,
            priority_gap=priority_gap,
            skill_dna=skill_dna,
            overall_skill=overall_skill,
            learner_type=learner_type,
            roadmap_topics=roadmap_topics,
            radar_accuracy=radar_accuracy,
            radar_consistency=radar_consistency,
            radar_coverage=radar_coverage,
            radar_strength=radar_strength,
            radar_practice=radar_practice,
            readiness_radar=readiness_radar,
            readiness_radar_scores=radar_scores,
            readiness_score=readiness_score,
            readiness_status=readiness_status,
            readiness_icon=readiness_icon,
            readiness_message=readiness_message,
            exam_readiness_radar_score=exam_readiness_radar_score,
            exam_readiness_score=exam_readiness_score,
            readiness_radar_score=readiness_radar_score,
            risk_level=risk_level,
            risk_reason=risk_reason,
            risk_name=biggest_risk["name"],
            risk_score=biggest_risk["score"],
            recommended_action=recommended_action,
            weakest_area=weakest_area,
            weakest_percentage=weakest_percentage,
            biggest_risk=biggest_risk,
            topic_risk=topic_risk,
            risk_candidates=risk_candidates,
            next_action=next_action,
            xp=xp,
            level=level,
            xp_progress=xp_progress,
            xp_to_next=xp_to_next
        )

    # ==========================================
    # STUDY PLANNER
    # ==========================================

    @app.route("/study-planner")
    @login_required
    def study_planner():

        plans = StudyPlan.query.filter_by(
            user_id=current_user.id
        ).order_by(
            StudyPlan.created_at.desc()
        ).all()

        active_plan = None
        tasks = []

        plan_id = request.args.get(
            "plan_id",
            type=int
        )

        if plan_id:

            active_plan = StudyPlan.query.filter_by(
                id=plan_id,
                user_id=current_user.id
            ).first_or_404()

        elif plans:

            active_plan = plans[0]

        if active_plan:

            tasks = sorted(
                active_plan.tasks,
                key=lambda task: (
                    task.task_date,
                    task.start_time or ""
                )
            )

        total_tasks = len(tasks)

        completed_tasks = sum(
            1
            for task in tasks
            if task.status == "completed"
        )

        pending_tasks = (
            total_tasks
            - completed_tasks
        )

        progress_percentage = (
            round(
                (
                    completed_tasks
                    / total_tasks
                ) * 100,
                2
            )
            if total_tasks
            else 0
        )

        return render_template(
            "study_planner.html",
            plans=plans,
            active_plan=active_plan,
            tasks=tasks,
            total_tasks=total_tasks,
            completed_tasks=completed_tasks,
            pending_tasks=pending_tasks,
            progress_percentage=progress_percentage,
            today=date.today()
        )

    # ==========================================
    # CREATE AI STUDY PLAN
    # ==========================================

    @app.route(
        "/study-planner/create",
        methods=["POST"]
    )
    @login_required
    def create_study_plan():

        title = request.form.get(
            "title",
            "My Study Plan"
        ).strip()

        start_date_value = request.form.get(
            "start_date",
            ""
        ).strip()

        end_date_value = request.form.get(
            "end_date",
            ""
        ).strip()

        subjects_input = request.form.get(
            "subjects",
            ""
        ).strip()

        topics_input = request.form.get(
            "topics",
            ""
        ).strip()

        daily_hours_value = request.form.get(
            "daily_hours",
            "3"
        ).strip()

        preferred_start_time = request.form.get(
            "start_time",
            "09:00"
        ).strip()

        if not title or len(title) > 150:

            flash(
                "Please enter a valid study plan title.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        try:

            start_date = date.fromisoformat(
                start_date_value
            )

            end_date = date.fromisoformat(
                end_date_value
            )

            daily_hours = float(
                daily_hours_value
            )

        except (
            ValueError,
            TypeError
        ):

            flash(
                "Please enter valid dates and daily study hours.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if start_date < date.today():

            flash(
                "The study plan cannot start in the past.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if end_date < start_date:

            flash(
                "End date must be after the start date.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if (
            end_date - start_date
        ).days > 365:

            flash(
                "A study plan cannot be longer than one year.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if not 0.5 <= daily_hours <= 12:

            flash(
                "Daily study hours must be between 0.5 and 12.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if not subjects_input:

            student_profile = StudentProfile.query.filter_by(
                user_id=current_user.id
            ).first()

            if student_profile:

                subjects_input = ", ".join(
                    subject.subject_name
                    for subject in student_profile.subjects
                )

        if not subjects_input:

            flash(
                "Please add subjects in the Subjects section "
                "or enter subjects for your study plan.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        if (
            len(subjects_input) > 1000
            or len(topics_input) > 2000
        ):

            flash(
                "Subjects or topics input is too long.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        api_key = app.config.get(
            "GEMINI_API_KEY"
        )

        if not api_key:

            flash(
                "Gemini API configuration is missing.",
                "error"
            )

            return redirect(
                url_for("study_planner")
            )

        total_days = (
            end_date - start_date
        ).days + 1

        prompt = f"""
You are an expert academic study planner.

Create a realistic, personalized study timetable for a student.

STUDY PLAN TITLE:
{title}

SUBJECTS:
{subjects_input}

TOPICS TO COVER:
{topics_input or "Choose important foundational topics from the listed subjects."}

START DATE:
{start_date.isoformat()}

END DATE:
{end_date.isoformat()}

TOTAL DAYS:
{total_days}

DAILY STUDY TIME:
{daily_hours} hours

PREFERRED DAILY START TIME:
{preferred_start_time}

REQUIREMENTS:

1. Distribute tasks across the complete date range.
2. Cover all listed subjects.
3. Divide large topics into manageable tasks.
4. Schedule revision and practice sessions.
5. Give each task a clear description.
6. Keep total daily task duration within available study hours.
7. Use realistic task durations.
8. Use priorities High, Medium, or Low.
9. Use dates in YYYY-MM-DD format.
10. Use 24-hour time format HH:MM.
11. Do not schedule tasks outside the specified date range.
12. Avoid unnecessary tasks and duplicate topics.

Return ONLY valid JSON:

{{
    "tasks": [
        {{
            "subject": "Mathematics",
            "topic": "Introduction",
            "description": "Study concepts and solve practice questions.",
            "task_date": "{start_date.isoformat()}",
            "start_time": "{preferred_start_time}",
            "duration_minutes": 60,
            "priority": "High"
        }}
    ]
}}
"""

        try:

            client = genai.Client(
                api_key=api_key
            )

            generation_config = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.5,
                max_output_tokens=8000
            )

            response = generate_gemini_response(
                client=client,
                contents=prompt,
                generation_config=generation_config
            )

            response_text = response.text.strip()

            response_text = re.sub(
                r"^```(?:json)?\s*",
                "",
                response_text,
                flags=re.IGNORECASE
            )

            response_text = re.sub(
                r"\s*```$",
                "",
                response_text
            )

            plan_data = json.loads(
                response_text
            )

            generated_tasks = plan_data.get(
                "tasks",
                []
            )

            if (
                not isinstance(
                    generated_tasks,
                    list
                )
                or not generated_tasks
            ):

                raise ValueError(
                    "Gemini did not return any valid study tasks."
                )

            validated_tasks = []


            for item in generated_tasks:

                if not isinstance(
                    item,
                    dict
                ):
                    continue

                subject = str(
                    item.get(
                        "subject",
                        ""
                    )
                ).strip()

                topic = str(
                    item.get(
                        "topic",
                        ""
                    )
                ).strip()

                description = str(
                    item.get(
                        "description",
                        ""
                    )
                ).strip()

                task_date_value = str(
                    item.get(
                        "task_date",
                        ""
                    )
                ).strip()

                start_time = str(
                    item.get(
                        "start_time",
                        "09:00"
                    )
                ).strip()

                priority = str(
                    item.get(
                        "priority",
                        "Medium"
                    )
                ).strip().capitalize()

                try:

                    task_date = date.fromisoformat(
                        task_date_value
                    )

                    duration_minutes = int(
                        item.get(
                            "duration_minutes",
                            60
                        )
                    )

                except (
                    ValueError,
                    TypeError
                ):
                    continue

                if (
                    not subject
                    or not topic
                    or not description
                    or task_date < start_date
                    or task_date > end_date
                    or not 1 <= duration_minutes <= 720
                ):
                    continue

                if priority not in [
                    "High",
                    "Medium",
                    "Low"
                ]:
                    priority = "Medium"

                if not re.fullmatch(
                    r"(?:[01]\d|2[0-3]):[0-5]\d",
                    start_time
                ):
                    start_time = preferred_start_time

                validated_tasks.append({
                    "subject": subject[:100],
                    "topic": topic[:200],
                    "description": description[:1000],
                    "task_date": task_date,
                    "start_time": start_time,
                    "duration_minutes": duration_minutes,
                    "priority": priority
                })

            # ==========================================
            # ENFORCE USER'S PREFERRED DAILY START TIME
            # ==========================================

            # Group tasks by date
            tasks_by_date = {}

            for task in validated_tasks:
                task_date_key = task["task_date"]

                if task_date_key not in tasks_by_date:
                    tasks_by_date[task_date_key] = []

                tasks_by_date[task_date_key].append(task)

            # Ensure the first task of each day starts
            # at the time entered by the user.
            for task_date_key, daily_tasks in tasks_by_date.items():

                daily_tasks.sort(
                    key=lambda task: task["start_time"]
                )

                daily_tasks[0]["start_time"] = preferred_start_time
            if not validated_tasks:

                raise ValueError(
                    "Gemini did not generate valid tasks for the selected dates."
                )

            new_plan = StudyPlan(
                user_id=current_user.id,
                title=title,
                start_date=start_date,
                end_date=end_date
            )

            db.session.add(new_plan)
            db.session.flush()

            for item in validated_tasks:

                new_task = StudyTask(
                    plan_id=new_plan.id,
                    subject=item["subject"],
                    topic=item["topic"],
                    description=item["description"],
                    task_date=item["task_date"],
                    start_time=item["start_time"],
                    duration_minutes=item[
                        "duration_minutes"
                    ],
                    priority=item["priority"],
                    status="pending"
                )

                db.session.add(new_task)

            db.session.commit()

            flash(
                "Your personalized AI study plan has been created successfully!",
                "success"
            )

            return redirect(
                url_for(
                    "study_planner",
                    plan_id=new_plan.id
                )
            )

        except APIError:

            db.session.rollback()

            app.logger.exception(
                "Gemini study planner API error"
            )

            flash(
                "Gemini AI is temporarily unavailable. Please try again.",
                "error"
            )

        except (
            ValueError,
            json.JSONDecodeError
        ):

            db.session.rollback()

            app.logger.exception(
                "Invalid AI study plan response"
            )

            flash(
                "Could not generate a valid study plan. Please try again.",
                "error"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Study plan creation error"
            )

            flash(
                "Something went wrong while creating your study plan.",
                "error"
            )

        return redirect(
            url_for("study_planner")
        )

    # ==========================================
    # TOGGLE STUDY TASK
    # ==========================================

    @app.route(
        "/study-task/<int:task_id>/toggle",
        methods=["POST"]
    )
    @login_required
    def toggle_study_task(task_id):

        task = StudyTask.query.join(
            StudyPlan,
            StudyTask.plan_id == StudyPlan.id
        ).filter(
            StudyTask.id == task_id,
            StudyPlan.user_id == current_user.id
        ).first_or_404()

        try:

            if task.status == "completed":

                task.status = "pending"
                task.completed_at = None

                flash(
                    "Task marked as pending.",
                    "success"
                )

            else:

                task.status = "completed"
                task.completed_at = datetime.utcnow()

                flash(
                    "Great work! Study task completed.",
                    "success"
                )

            db.session.commit()

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Study task status update error"
            )

            flash(
                "Unable to update the task status.",
                "error"
            )

        return redirect(
            url_for(
                "study_planner",
                plan_id=task.plan_id
            )
        )

    # ==========================================
    # DELETE STUDY TASK
    # ==========================================

    @app.route(
        "/study-task/<int:task_id>/delete",
        methods=["POST"]
    )
    @login_required
    def delete_study_task(task_id):

        task = StudyTask.query.join(
            StudyPlan,
            StudyTask.plan_id == StudyPlan.id
        ).filter(
            StudyTask.id == task_id,
            StudyPlan.user_id == current_user.id
        ).first_or_404()

        plan_id = task.plan_id

        try:

            db.session.delete(task)
            db.session.commit()

            flash(
                "Study task deleted successfully.",
                "success"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Study task deletion error"
            )

            flash(
                "Unable to delete this study task.",
                "error"
            )

        return redirect(
            url_for(
                "study_planner",
                plan_id=plan_id
            )
        )

    # ==========================================
    # DELETE COMPLETE STUDY PLAN
    # ==========================================

    @app.route(
        "/study-planner/<int:plan_id>/delete",
        methods=["POST"]
    )
    @login_required
    def delete_study_plan(plan_id):

        plan = StudyPlan.query.filter_by(
            id=plan_id,
            user_id=current_user.id
        ).first_or_404()

        try:

            db.session.delete(plan)
            db.session.commit()

            flash(
                "Study plan and all its tasks deleted successfully.",
                "success"
            )

        except Exception:

            db.session.rollback()

            app.logger.exception(
                "Study plan deletion error"
            )

            flash(
                "Unable to delete this study plan.",
                "error"
            )

        return redirect(
            url_for("study_planner")
        )

    # ==========================================
    # AI CAREER GUIDANCE
    # ==========================================

    @app.route(
        "/career-guidance",
        methods=["GET", "POST"]
    )
    @login_required
    def career_guidance():

        career = ""
        roadmap_days = ""
        career_data = None

        # ==========================================
        # OPEN PAGE
        # ==========================================

        if request.method == "GET":

            return render_template(
                "career_guidance.html",
                career=career,
                roadmap_days=roadmap_days,
                career_data=career_data
            )

        # ==========================================
        # GET FORM DATA
        # ==========================================

        career = request.form.get(
            "career",
            ""
        ).strip()

        roadmap_days = request.form.get(
            "roadmap_days",
            ""
        ).strip()

        # ==========================================
        # VALIDATE CAREER
        # ==========================================

        if not career:

            flash(
                "Please enter a career you want to explore.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        if len(career) > 150:

            flash(
                "Career name is too long. Please enter a shorter career name.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # VALIDATE ROADMAP DAYS
        # ==========================================

        try:

            roadmap_days_int = int(
                roadmap_days
            )

        except (
            ValueError,
            TypeError
        ):

            flash(
                "Please enter a valid number of roadmap days.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # ALLOW 1 TO 365 DAYS
        # ==========================================

        if roadmap_days_int < 1:

            flash(
                "Your roadmap must be at least 1 day.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        if roadmap_days_int > 365:

            flash(
                "Roadmap duration cannot exceed 365 days.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # GEMINI API KEY
        # ==========================================

        api_key = app.config.get(
            "GEMINI_API_KEY"
        )

        if not api_key:

            flash(
                "Gemini API key is missing. Please check your .env file.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # STUDENT PROFILE
        # ==========================================

        student_profile = get_student_profile()

        student_subjects = ", ".join(
            subject.subject_name
            for subject in student_profile.subjects
        )

        student_context = f"""
Education Level:
{student_profile.education_level or "Not specified"}

Institution:
{student_profile.institution or "Not specified"}

Year of Study:
{student_profile.year_of_study or "Not specified"}

Stream:
{student_profile.stream or "Not specified"}

Target Exam:
{student_profile.target_exam or "Not specified"}

Preferred Language:
{student_profile.preferred_language or "English"}

Subjects:
{student_subjects or "Not specified"}

Bio:
{student_profile.bio or "Not specified"}
"""

        # ==========================================
        # CAREER ROADMAP PROMPT
        # ==========================================

        prompt = f"""
You are ExamPrep AI, an expert career guidance and learning-roadmap
assistant for college students.

The student wants a detailed learning roadmap for this specific career:

CAREER:
{career}

SELECTED ROADMAP DURATION:
{roadmap_days_int} DAYS

STUDENT PROFILE:
{student_context}

==================================================
MAIN OBJECTIVE
==================================================

Create a detailed, practical and personalized career roadmap
specifically for "{career}".

The roadmap must fit EXACTLY into {roadmap_days_int} days.

The roadmap should take the student from their current level toward
career readiness.

Do NOT create a generic roadmap.

The roadmap must be SPECIFIC to:

1. The selected career.
2. The student's education level.
3. The student's year of study.
4. The student's stream.
5. The student's existing subjects.
6. The student's target exam when relevant.
7. The student's likely beginner/intermediate level.

==================================================
EXACT DAY REQUIREMENT
==================================================

You MUST generate exactly {roadmap_days_int} roadmap entries.

Required sequence:

Day 1
Day 2
Day 3
...
Day {roadmap_days_int}

Rules:

- Never skip a day.
- Never duplicate a day number.
- Never generate fewer days.
- Never generate more days.
- Day numbers must be integers.
- Day 1 must be the beginning of the roadmap.
- Day {roadmap_days_int} must be the final day.

If the duration is short, compress the learning intelligently.

If the duration is long, progressively deepen the learning instead of
repeating the same content.

==================================================
ROADMAP PROGRESSION
==================================================

The roadmap should normally progress through appropriate stages such as:

FOUNDATION
- Career understanding
- Prerequisites
- Core concepts
- Basic terminology

CORE SKILLS
- Important technologies
- Tools
- Programming or technical skills
- Subject knowledge
- Problem solving

PRACTICE
- Exercises
- Questions
- Small practical tasks
- Debugging
- Case studies

PROJECT DEVELOPMENT
- Mini projects
- Intermediate projects
- Career-specific project work
- Real-world problem solving

ADVANCED SKILLS
- Advanced concepts
- Industry practices
- Optimization
- Architecture
- Advanced tools where relevant

CAREER PREPARATION
- Resume
- GitHub
- Portfolio
- LinkedIn
- Internship preparation
- Interview preparation
- Technical interview questions
- Final revision

Do NOT force every stage if the selected duration is very short.

Adapt the stages to the selected number of days.

==================================================
EVERY DAY MUST BE DETAILED
==================================================

Every roadmap day MUST contain:

1. day
2. title
3. phase
4. topics
5. learning_points
6. tasks
7. practical_task
8. tools
9. estimated study hours
10. checkpoint
11. expected outcome

The content should be useful enough that the student knows exactly
what they need to do that day.

==================================================
DAILY TASK RULE
==================================================

Each day should contain realistic tasks.

For example:

Bad:
"Learn Python."

Good:
"Study Python functions, parameters and return values, then write
three small programs using functions."

Bad:
"Learn machine learning."

Good:
"Study supervised learning, classification and regression, then train
a simple classification model on a small dataset."

Tasks should contain ACTIONS.

Use verbs such as:

- Learn
- Read
- Watch
- Implement
- Code
- Practise
- Solve
- Build
- Test
- Debug
- Revise
- Compare
- Document
- Deploy
- Prepare

==================================================
PRACTICAL WORK
==================================================

Whenever appropriate, include hands-on practical work.

Examples:

- Write code
- Solve problems
- Build a mini project
- Analyse a dataset
- Create a database
- Build an API
- Train a model
- Design a UI
- Deploy an application
- Create documentation
- Push work to GitHub
- Practise interview questions

If the career is not programming-related, choose appropriate practical
activities for that career.

==================================================
PROJECT DEVELOPMENT
==================================================

Projects should be relevant to "{career}".

Where appropriate:

- Start with a small project.
- Build an intermediate project.
- Build one strong portfolio project.
- Include project documentation.
- Include GitHub or portfolio preparation.
- Explain what the project demonstrates.

Do not recommend random projects unrelated to the career.

==================================================
INTERNSHIP PREPARATION
==================================================

Include internship preparation in suitable later days.

This may include:

- Resume preparation
- GitHub preparation
- Portfolio preparation
- LinkedIn preparation
- Finding internship opportunities
- Application strategy
- Technical interview preparation
- HR interview preparation
- Project explanation practice

==================================================
INTERVIEW PREPARATION
==================================================

Near the end of the roadmap, include:

- Core concept revision
- Career-specific technical questions
- Coding/problem-solving practice where relevant
- Project explanation
- Resume-based questions
- HR questions
- Mock interview practice
- Final revision

==================================================
LONG ROADMAP RULE
==================================================

For roadmaps longer than 30 days, do NOT fill days with meaningless
repetition.

Instead progressively introduce:

- New concepts
- New tools
- New difficulty levels
- Practice
- Projects
- Revision cycles
- Real-world applications
- Portfolio work
- Career preparation

For a 90-day roadmap, for example, the student should clearly become
more advanced from Day 1 to Day 90.

For a 180-day or 365-day roadmap, use multiple learning cycles and
projects instead of repeating the same lesson.

==================================================
STUDY HOURS
==================================================

Set realistic study hours.

For a college student, normally use approximately:

1 to 4 hours per day.

Do not assign unrealistic workloads.

Study hours may be lower on revision, project or career-preparation
days when appropriate.

==================================================
PERSONALIZATION
==================================================

Use the student's profile.

For example:

If the student is a CSE student:
- Include programming.
- Include data structures where relevant.
- Include databases where relevant.
- Include software development tools where relevant.

If the student already has relevant subjects:
- Build on those subjects.
- Avoid explaining obvious prerequisites repeatedly.

If information is missing:
- Make reasonable beginner-friendly assumptions.

==================================================
CAREER INFORMATION
==================================================

Also provide:

1. Career overview.
2. Why this career may suit the student.
3. Required skills.
4. Subjects to focus on.
5. Technologies and tools.
6. Recommended projects.
7. Internship preparation.
8. Possible job roles.
9. Higher education options.
10. Certifications.
11. Common mistakes.
12. Personalized advice.

Do not guarantee employment, salary or job placement.

==================================================
IMPORTANT OUTPUT RULE
==================================================

Return ONLY valid JSON.

Do NOT use Markdown.

Do NOT use ```json.

Do NOT write explanations outside JSON.

Use this EXACT structure:

{{
    "career_title": "{career}",

    "roadmap_days": {roadmap_days_int},

    "overview": "Detailed but concise explanation of the career.",

    "why_choose": [
        "Reason 1",
        "Reason 2",
        "Reason 3",
        "Reason 4"
    ],

    "skills": [
        "Skill 1",
        "Skill 2",
        "Skill 3",
        "Skill 4",
        "Skill 5",
        "Skill 6"
    ],

    "subjects": [
        "Subject 1",
        "Subject 2",
        "Subject 3",
        "Subject 4"
    ],

    "tools": [
        "Tool 1",
        "Tool 2",
        "Tool 3",
        "Tool 4",
        "Tool 5"
    ],

    "roadmap": [
        {{
            "day": 1,

            "title": "Specific Day 1 title",

            "phase": "Foundation",

            "topics": [
                "Specific topic 1",
                "Specific topic 2"
            ],

            "learning_points": [
                "Specific concept to learn",
                "Specific concept to understand"
            ],

            "tasks": [
                "Actionable task 1",
                "Actionable task 2",
                "Actionable task 3"
            ],

            "practical_task": "A specific hands-on activity.",

            "tools": [
                "Tool or technology"
            ],

            "study_hours": 2,

            "checkpoint": "A short checkpoint or revision activity.",

            "expected_outcome": "What the student should be able to do after completing this day."
        }}
    ],

    "projects": [
        "Career-specific Project 1",
        "Career-specific Project 2",
        "Career-specific Project 3"
    ],

    "internship_preparation": [
        "Internship preparation step 1",
        "Internship preparation step 2",
        "Internship preparation step 3",
        "Internship preparation step 4"
    ],

    "job_roles": [
        "Relevant Job Role 1",
        "Relevant Job Role 2",
        "Relevant Job Role 3",
        "Relevant Job Role 4"
    ],

    "higher_education": [
        "Relevant higher education option 1",
        "Relevant higher education option 2"
    ],

    "certifications": [
        "Relevant certification 1",
        "Relevant certification 2",
        "Relevant certification 3"
    ],

    "timeline": "{roadmap_days_int} days",

    "mistakes": [
        "Common mistake 1",
        "Common mistake 2",
        "Common mistake 3",
        "Common mistake 4"
    ],

    "personalized_advice": [
        "Personalized advice 1",
        "Personalized advice 2",
        "Personalized advice 3",
        "Personalized advice 4"
    ]
}}

Remember:

The roadmap array MUST contain exactly {roadmap_days_int} objects.

Day numbers MUST be:

1, 2, 3, ... {roadmap_days_int}

Do not skip any number.
Do not add any number outside the selected range.
"""

        # ==========================================
        # CALL GEMINI
        # ==========================================

        try:

            client = genai.Client(
                api_key=api_key
            )

            # Increased output capacity for detailed
            # career roadmaps, especially longer plans.
            generation_config = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.4,
                max_output_tokens=30000
            )

            response = generate_gemini_response(
                client=client,
                contents=prompt,
                generation_config=generation_config
            )

            response_text = response.text.strip()

            # ==========================================
            # REMOVE MARKDOWN CODE FENCES
            # ==========================================

            response_text = re.sub(
                r"^```(?:json)?\s*",
                "",
                response_text,
                flags=re.IGNORECASE
            )

            response_text = re.sub(
                r"\s*```$",
                "",
                response_text
            )

            response_text = response_text.strip()

            # ==========================================
            # CONVERT JSON
            # ==========================================

            career_data = json.loads(
                response_text
            )

            if not isinstance(
                career_data,
                dict
            ):

                raise ValueError(
                    "Invalid career guidance response."
                )

            # ==========================================
            # VALIDATE ROADMAP
            # ==========================================

            roadmap = career_data.get(
                "roadmap",
                []
            )

            if not isinstance(
                roadmap,
                list
            ):

                raise ValueError(
                    "AI returned an invalid roadmap."
                )

            # ==========================================
            # EXACT NUMBER OF DAYS
            # ==========================================

            if len(roadmap) != roadmap_days_int:

                raise ValueError(
                    f"AI generated {len(roadmap)} days "
                    f"instead of exactly {roadmap_days_int} days. "
                    f"Please click Generate Roadmap again."
                )

            # ==========================================
            # VALIDATE EVERY DAY
            # ==========================================

            for index, day_data in enumerate(
                roadmap,
                start=1
            ):

                if not isinstance(
                    day_data,
                    dict
                ):

                    raise ValueError(
                        f"Day {index} is invalid."
                    )

                # --------------------------------------
                # DAY NUMBER
                # --------------------------------------

                try:

                    day_number = int(
                        day_data.get(
                            "day"
                        )
                    )

                except (
                    ValueError,
                    TypeError
                ):

                    raise ValueError(
                        f"Day {index} has an invalid day number."
                    )

                if day_number != index:

                    raise ValueError(
                        "Roadmap days are not sequential. "
                        f"Expected Day {index}, received Day {day_number}."
                    )

                # --------------------------------------
                # TITLE
                # --------------------------------------

                title = str(
                    day_data.get(
                        "title",
                        ""
                    )
                ).strip()

                if not title:

                    raise ValueError(
                        f"Day {index} is missing its title."
                    )

                # --------------------------------------
                # PHASE
                # --------------------------------------

                phase = str(
                    day_data.get(
                        "phase",
                        ""
                    )
                ).strip()

                if not phase:

                    phase = "Skill Development"

                # --------------------------------------
                # TOPICS
                # --------------------------------------

                topics = day_data.get(
                    "topics",
                    []
                )

                if not isinstance(
                    topics,
                    list
                ):

                    raise ValueError(
                        f"Day {index} has invalid topics."
                    )

                topics = [
                    str(topic).strip()
                    for topic in topics
                    if str(topic).strip()
                ]

                if not topics:

                    raise ValueError(
                        f"Day {index} must contain at least one topic."
                    )

                # --------------------------------------
                # LEARNING POINTS
                # --------------------------------------

                learning_points = day_data.get(
                    "learning_points",
                    []
                )

                if not isinstance(
                    learning_points,
                    list
                ):

                    learning_points = []

                learning_points = [
                    str(point).strip()
                    for point in learning_points
                    if str(point).strip()
                ]

                # --------------------------------------
                # TASKS
                # --------------------------------------

                tasks = day_data.get(
                    "tasks",
                    []
                )

                if not isinstance(
                    tasks,
                    list
                ):

                    raise ValueError(
                        f"Day {index} has invalid tasks."
                    )

                tasks = [
                    str(task).strip()
                    for task in tasks
                    if str(task).strip()
                ]

                if not tasks:

                    raise ValueError(
                        f"Day {index} must contain at least one task."
                    )

                # --------------------------------------
                # PRACTICAL TASK
                # --------------------------------------

                practical_task = str(
                    day_data.get(
                        "practical_task",
                        ""
                    )
                ).strip()

                if not practical_task:

                    practical_task = (
                        "Complete a practical exercise related "
                        "to today's learning."
                    )

                # --------------------------------------
                # TOOLS
                # --------------------------------------

                day_tools = day_data.get(
                    "tools",
                    []
                )

                if not isinstance(
                    day_tools,
                    list
                ):

                    day_tools = []

                day_tools = [
                    str(tool).strip()
                    for tool in day_tools
                    if str(tool).strip()
                ]

                # --------------------------------------
                # STUDY HOURS
                # --------------------------------------

                try:

                    study_hours = float(
                        day_data.get(
                            "study_hours",
                            0
                        )
                    )

                except (
                    ValueError,
                    TypeError
                ):

                    raise ValueError(
                        f"Day {index} has invalid study hours."
                    )

                if study_hours <= 0:

                    raise ValueError(
                        f"Day {index} must have valid study hours."
                    )

                if study_hours > 12:

                    raise ValueError(
                        f"Day {index} has an unrealistic study duration."
                    )

                # --------------------------------------
                # CHECKPOINT
                # --------------------------------------

                checkpoint = str(
                    day_data.get(
                        "checkpoint",
                        ""
                    )
                ).strip()

                if not checkpoint:

                    checkpoint = (
                        "Review today's learning and check "
                        "whether the practical task was completed."
                    )

                # --------------------------------------
                # EXPECTED OUTCOME
                # --------------------------------------

                expected_outcome = str(
                    day_data.get(
                        "expected_outcome",
                        ""
                    )
                ).strip()

                if not expected_outcome:

                    raise ValueError(
                        f"Day {index} is missing its expected outcome."
                    )

                # --------------------------------------
                # SAVE CLEANED VALUES
                # --------------------------------------

                day_data["day"] = day_number
                day_data["title"] = title
                day_data["phase"] = phase
                day_data["topics"] = topics
                day_data["learning_points"] = (
                    learning_points
                )
                day_data["tasks"] = tasks
                day_data["practical_task"] = (
                    practical_task
                )
                day_data["tools"] = day_tools
                day_data["study_hours"] = study_hours
                day_data["checkpoint"] = checkpoint
                day_data["expected_outcome"] = (
                    expected_outcome
                )

            # ==========================================
            # FORCE SERVER-SIDE VALUES
            # ==========================================

            career_data["career_title"] = (
                career_data.get(
                    "career_title"
                )
                or career
            )

            career_data["roadmap_days"] = (
                roadmap_days_int
            )

            career_data["timeline"] = (
                f"{roadmap_days_int} days"
            )

            # ==========================================
            # DEFAULT LIST VALUES
            # ==========================================

            list_fields = [
                "why_choose",
                "skills",
                "subjects",
                "tools",
                "projects",
                "internship_preparation",
                "job_roles",
                "higher_education",
                "certifications",
                "mistakes",
                "personalized_advice"
            ]

            for field in list_fields:

                value = career_data.get(
                    field,
                    []
                )

                if not isinstance(
                    value,
                    list
                ):

                    value = []

                career_data[field] = [
                    str(item).strip()
                    for item in value
                    if str(item).strip()
                ]

            # ==========================================
            # SUCCESS MESSAGE
            # ==========================================

            flash(
                f"Your detailed {roadmap_days_int}-day "
                f"personalized career roadmap is ready!",
                "success"
            )

        # ==========================================
        # GEMINI API ERROR
        # ==========================================

        except APIError:

            app.logger.exception(
                "Gemini career guidance API error"
            )

            flash(
                "Gemini AI is temporarily unavailable. "
                "Please try again.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # INVALID JSON
        # ==========================================

        except json.JSONDecodeError:

            app.logger.exception(
                "Invalid JSON returned by Gemini"
            )

            flash(
                "AI returned an incomplete or invalid roadmap. "
                "Please try again.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # VALIDATION ERROR
        # ==========================================

        except ValueError as error:

            app.logger.exception(
                "Career guidance validation error"
            )

            flash(
                str(error),
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # OTHER ERROR
        # ==========================================

        except Exception:

            app.logger.exception(
                "Career guidance error"
            )

            flash(
                "Something went wrong while generating "
                "your career roadmap. Please try again.",
                "error"
            )

            return redirect(
                url_for("career_guidance")
            )

        # ==========================================
        # DISPLAY RESULT
        # ==========================================

        return render_template(
            "career_guidance.html",
            career=career,
            roadmap_days=roadmap_days_int,
            career_data=career_data
        )

    # ==========================================
    # CREATE DATABASE TABLES
    # ==========================================

    with app.app_context():
        db.create_all()

    return app


# ==========================================
# RUN APPLICATION
# ==========================================

# Create Flask application instance for Vercel
app = create_app()

# Run locally only
if __name__ == "__main__":
    app.run(debug=True)
