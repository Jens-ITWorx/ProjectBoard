from datetime import datetime
from sqlalchemy import DateTime,func
from uuid import UUID
from sqlalchemy import BigInteger,Integer,Text,JSON
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

class ContextChange(Base):
    __tablename__="context_change"
    recorded_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),server_default=func.now())
    seq:Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True,autoincrement=True)
    project_id:Mapped[UUID]=mapped_column()
    entity:Mapped[str]=mapped_column(Text)
    operation:Mapped[str]=mapped_column(Text)
    record:Mapped[dict]=mapped_column(JSON)
