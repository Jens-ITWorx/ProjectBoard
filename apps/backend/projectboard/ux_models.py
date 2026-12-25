from uuid import UUID
from sqlalchemy import ForeignKey,String,BigInteger
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base
class NotificationCursor(Base):
    __tablename__="notification_cursor"
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id"),primary_key=True)
    subject:Mapped[str]=mapped_column(String(255),primary_key=True)
    seen_seq:Mapped[int]=mapped_column(BigInteger,default=0)

class NotificationRead(Base):
    __tablename__="notification_read"
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id"),primary_key=True)
    subject:Mapped[str]=mapped_column(String(255),primary_key=True)
    seq:Mapped[int]=mapped_column(ForeignKey("context_change.seq"),primary_key=True,index=True)
