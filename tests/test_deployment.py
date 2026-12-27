import json
import os
from types import SimpleNamespace

import pytest
from flask import Flask

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.pop("GEMINI_API_KEY", None)

import app as app_module
from config import Config, get_database_uri
from extensions import db
from models import Quiz


flask_app = app_module.app


@pytest.fixture(autouse=True)
def reset_database():
    flask_app.config.update(TESTING=True, SECRET_KEY="test-secret")

    with flask_app.app_context():
        db.drop_all()
        db.create_all()

    yield

    with flask_app.app_context():
        db.session.remove()
        db.drop_all()


def register(client):
    response = client.post(
        "/register",
        data={
            "name": "Test Student",
            "email": "student@example.com",
            "password": "password123",
            "confirm_password": "password123"
        }
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_vercel_entrypoint_and_database_configuration():
    assert isinstance(flask_app, Flask)
    assert Config.SQLALCHEMY_DATABASE_URI == "sqlite:///:memory:"
    assert "home" in flask_app.view_functions


def test_serverless_database_fallback(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert get_database_uri() == "sqlite:////tmp/examprep.db"


def test_home_registration_login_and_dashboard():
    client = flask_app.test_client()

    assert client.get("/").status_code == 200

    register(client)
    assert client.get("/dashboard").status_code == 200

    assert client.post("/logout").status_code == 302

    response = client.post(
        "/login",
        data={
            "email": "student@example.com",
            "password": "password123"
        }
    )

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


@pytest.mark.parametrize(
    "path",
    [
        "/dashboard",
        "/profile",
        "/edit-profile",
        "/subjects",
        "/ai-tutor",
        "/quizzes",
        "/quiz/create",
        "/progress-dashboard",
        "/skill-gap",
        "/study-planner",
        "/career-guidance",
        "/performance"
    ]
)
def test_authenticated_template_routes(path):
    client = flask_app.test_client()
    register(client)

    response = client.get(path)

    assert response.status_code == 200


def test_quiz_generation_and_submission(monkeypatch):
    client = flask_app.test_client()
    register(client)

    quiz_response = {
        "questions": [
            {
                "question": "What is 2 + 2?",
                "option_a": "3",
                "option_b": "4",
                "option_c": "5",
                "option_d": "6",
                "correct_answer": "B",
                "explanation": "2 + 2 equals 4."
            }
        ]
    }

    class FakeModels:
        def generate_content(self, **kwargs):
            return SimpleNamespace(text=json.dumps(quiz_response))

    class FakeClient:
        def __init__(self, api_key):
            self.models = FakeModels()

    monkeypatch.setattr(app_module.genai, "Client", FakeClient)
    flask_app.config.update(
        GEMINI_API_KEY="test-key",
        GEMINI_MODEL="test-model"
    )

    response = client.post(
        "/quiz/create",
        data={
            "subject": "Mathematics",
            "topic": "Addition",
            "difficulty": "Easy",
            "total_questions": "1",
            "duration_minutes": "5"
        }
    )

    assert response.status_code == 302

    with flask_app.app_context():
        quiz = Quiz.query.one()
        question = quiz.questions[0]
        quiz_id = quiz.id
        question_id = question.id

    response = client.post(
        f"/quiz/{quiz_id}/submit",
        data={
            f"answer_{question_id}": "4",
            "time_taken": "30"
        }
    )

    assert response.status_code == 302

    with flask_app.app_context():
        quiz = db.session.get(Quiz, quiz_id)
        assert quiz.status == "completed"
        assert quiz.score == 1
