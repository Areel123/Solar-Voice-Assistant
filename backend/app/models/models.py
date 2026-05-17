from sqlalchemy import Column, Integer, String, DateTime, JSON, ForeignKey, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from backend.app.db.session import Base

class Call(Base):
    __tablename__ = "calls"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(String, unique=True, index=True)
    start_time = Column(DateTime(timezone=True), server_default=func.now())
    end_time = Column(DateTime(timezone=True), nullable=True)
    transcript = Column(JSON, nullable=True)  # Stores list of {"role": "...", "content": "..."}
    status = Column(String, default="completed")

    orders = relationship("Order", back_populates="call")

class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    call_id = Column(Integer, ForeignKey("calls.id"))
    customer_name = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    product = Column(String)
    quantity = Column(Integer, default=1)
    address = Column(Text, nullable=True)
    status = Column(String, default="pending")  # pending, confirmed, cancelled
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    call = relationship("Call", back_populates="orders")
