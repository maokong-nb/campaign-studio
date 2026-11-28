from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import JSON, Column, Integer, String, create_engine, event, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, declarative_base
from sqlalchemy.pool import StaticPool

from .schemas import initial_campaign

Base = declarative_base()


class Version(Base):
    __tablename__ = "campaign_versions"
    revision = Column(Integer, primary_key=True, autoincrement=False)
    config = Column(JSON, nullable=False)
    note = Column(String(500), nullable=False)


class Studio(Base):
    __tablename__ = "campaign_studio"
    id = Column(Integer, primary_key=True, autoincrement=False)
    revision = Column(Integer, nullable=False)
    published = Column(Integer)
    strategy = Column(JSON, nullable=False)
    report = Column(JSON, nullable=False)
    browser_report = Column(JSON, nullable=False, default=dict)


class Receipt(Base):
    __tablename__ = "campaign_receipts"
    scope = Column(String(64), primary_key=True)
    identity = Column(String(16), primary_key=True)
    session = Column(String(128), primary_key=True)


class Store:
    def __init__(self, url):
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        db_url = make_url(url)
        options = {}
        if db_url.get_backend_name() == "sqlite":
            opts = {"check_same_thread": False, "timeout": 15}
            options["connect_args"] = opts
            if db_url.database in (None, "", ":memory:"):
                options["poolclass"] = StaticPool
            else:
                Path(db_url.database).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(db_url, **options)
        if db_url.get_backend_name() == "sqlite":
            # Explicit BEGIN also gives read transactions a consistent snapshot.
            @event.listens_for(self.engine, "connect")
            def configure_sqlite(connection, _):
                connection.isolation_level = None

            @event.listens_for(self.engine, "begin")
            def begin_sqlite(connection):
                mode = connection.get_execution_options().get("sqlite_begin", "DEFERRED")
                connection.exec_driver_sql("BEGIN " + mode)

    @contextmanager
    def transaction(self, *, write=False):
        with self.engine.connect() as connection:
            if self.engine.dialect.name == "sqlite":
                connection = connection.execution_options(sqlite_begin="IMMEDIATE" if write else "DEFERRED")
            elif not write:
                connection = connection.execution_options(isolation_level="REPEATABLE READ")
            with Session(connection, expire_on_commit=False) as session, session.begin():
                yield session

    def initialize(self, strategy):
        Base.metadata.create_all(self.engine)
        try:
            with self.transaction(write=True) as session:
                if session.get(Studio, 1) is None:
                    session.add(Studio(id=1, revision=1, published=None, strategy=strategy,
                                       report={"before": 0, "after": 0, "total": 0, "steps": []}))
                    session.add(Version(revision=1, config=initial_campaign(), note="创建活动草稿"))
        except IntegrityError:
            # A second process can finish inserting both initial rows first.
            with self.transaction() as session:
                if session.get(Studio, 1) is None or session.get(Version, 1) is None:
                    raise


def studio_row(session, *, lock=False):
    statement = select(Studio).where(Studio.id == 1)
    if lock:
        statement = statement.with_for_update()
    return session.scalars(statement).one()


def state(session, studio):
    versions = session.execute(select(Version.revision, Version.note).order_by(Version.revision.desc())).all()
    return {
        "revision": studio.revision, "config": session.get(Version, studio.revision).config,
        "versions": [{"revision": item.revision, "note": item.note} for item in versions],
        "published": studio.published, "strategy": studio.strategy,
    }


def append_version(session, studio, config, note):
    studio.revision += 1
    session.add(Version(revision=studio.revision, config=config, note=note[:500]))
    session.flush()


def claimed_count(session, scope):
    return session.scalar(select(func.count()).select_from(Receipt).where(Receipt.scope == scope))
