"""Flask application factory for the Digital Evidence Chain-of-Custody System."""
import os

from flask import Flask, jsonify

from .config import Config
from .extensions import db


def create_app(config_object=Config):
    app = Flask(__name__)
    app.config.from_object(config_object)
    app.config["API_KEYS"] = Config.parse_api_keys()

    os.makedirs(app.config["EVIDENCE_STORE"], exist_ok=True)
    os.makedirs(os.path.join(app.root_path, "..", "instance"), exist_ok=True)

    db.init_app(app)

    # Import models so they are registered before create_all.
    from . import models  # noqa: F401

    from .blueprints.api import api
    from .blueprints.web import web

    app.register_blueprint(api)
    app.register_blueprint(web)

    with app.app_context():
        db.create_all()

    @app.errorhandler(413)
    def too_large(_e):
        return jsonify(error="uploaded file exceeds MAX_CONTENT_LENGTH"), 413

    @app.context_processor
    def inject_globals():
        return {"db_backend": app.config["DB_BACKEND"]}

    return app
