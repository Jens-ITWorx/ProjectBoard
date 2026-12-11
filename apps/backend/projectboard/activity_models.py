from uuid import UUID
from sqlalchemy import ForeignKey,String,Text
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

class RepositoryActivity(Base):
    __tablename__="repository_activity"
    repository_id:Mapped[UUID]=mapped_column(ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True)
    kind:Mapped[str]=mapped_column(String(32),primary_key=True)
    external_id:Mapped[str]=mapped_column(String(100),primary_key=True)
    title:Mapped[str]=mapped_column(Text)
    state:Mapped[str]=mapped_column(String(32))
