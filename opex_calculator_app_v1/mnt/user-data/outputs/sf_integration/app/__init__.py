"""
OpEx Calculator — Flask app factory.

Loads .env credentials at startup so the SF blueprint can authenticate
against Salesforce on every /sf/* request without re-reading.
"""
import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy

# Load .env early — before any blueprint imports get_sf().
# python-dotenv is optional; if not installed, env vars must be set the
# usual way (export SF_USERNAME=..., etc.).
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

db = SQLAlchemy()


def create_app(config_object=None):
    app = Flask(__name__, template_folder='templates')

    if config_object is None:
        from config import Config
        config_object = Config

    app.config.from_object(config_object)
    db.init_app(app)

    # Register blueprints
    from .calculator.routes import calculator_bp
    from .admin.routes      import admin_bp
    from .api.routes        import api_bp
    from .sf.routes         import sf_bp

    app.register_blueprint(calculator_bp)
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(api_bp)
    app.register_blueprint(sf_bp)        # exposes /sf/* endpoints

    with app.app_context():
        db.create_all()

    return app
