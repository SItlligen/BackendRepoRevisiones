from sqlmodel import Session, select
from ..models import Server
from ..schemas import ServerCreate

def create_server(session: Session, data: ServerCreate) -> Server:
    srv = Server.model_validate(data)
    session.add(srv)
    session.commit()
    session.refresh(srv)
    return srv

def list_servers(session: Session) -> list[Server]:
    return session.exec(select(Server)).all()
