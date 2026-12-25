"""Flask-SQLAlchemy'nin çalışma anında oluşturduğu modelin tip bilgisi."""

from flask_jwt_extended import JWTManager
from flask_sqlalchemy import SQLAlchemy
from flask_sqlalchemy.model import Model as FlaskModel
from sqlalchemy.orm import DeclarativeBase

class _Database(SQLAlchemy):
    class Model(FlaskModel, DeclarativeBase): ...

db: _Database
jwt: JWTManager
