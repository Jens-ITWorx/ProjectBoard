from uuid import UUID
from datetime import datetime
from sqlalchemy import ForeignKey,String,DateTime,func
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

class WebhookDelivery(Base):
    __tablename__="webhook_delivery"
    repository_id:Mapped[UUID]=mapped_column(ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True)
    delivery_id:Mapped[str]=mapped_column(String(100),primary_key=True)
    event:Mapped[str]=mapped_column(String(100))
    received_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())

    processed:Mapped[bool]=mapped_column(default=False,server_default='false')
