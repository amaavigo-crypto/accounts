
from app.database import engine, Base
from app import models_registry

Base.metadata.create_all(bind=engine)

print("Database tables created successfully!")
