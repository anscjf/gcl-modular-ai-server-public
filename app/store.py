import os, uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from sqlalchemy import create_engine, String, JSON, Float, DateTime, UniqueConstraint, select, update, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session
from sqlalchemy.exc import IntegrityError

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.getenv('DATA_DIR',str(ROOT/'data')))
DATA.mkdir(parents=True,exist_ok=True)
def utcnow():return datetime.now(timezone.utc)
def uid():return str(uuid.uuid4())

class Base(DeclarativeBase):pass
class Project(Base):
    __tablename__='projects'
    id:Mapped[str]=mapped_column(String(36),primary_key=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
    payload:Mapped[dict]=mapped_column(JSON)
    selected:Mapped[dict|None]=mapped_column(JSON,nullable=True)

class Job(Base):
    __tablename__='jobs'
    id:Mapped[str]=mapped_column(String(36),primary_key=True)
    project_id:Mapped[str]=mapped_column(String(36),index=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
    status:Mapped[str]=mapped_column(String(20),default='queued',index=True)
    stage:Mapped[str]=mapped_column(String(30),default='queued')
    progress:Mapped[float]=mapped_column(Float,default=0)
    priority:Mapped[str]=mapped_column(String(20),default='balanced')
    result:Mapped[dict|None]=mapped_column(JSON,nullable=True)
    error:Mapped[str|None]=mapped_column(String(1000),nullable=True)
    artifact:Mapped[str|None]=mapped_column(String(500),nullable=True)

class Event(Base):
    __tablename__='job_events'
    id:Mapped[str]=mapped_column(String(36),primary_key=True)
    job_id:Mapped[str]=mapped_column(String(36),index=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
    stage:Mapped[str]=mapped_column(String(30))
    message:Mapped[str]=mapped_column(String(500))

class SensorBase(DeclarativeBase):pass
class Reading(SensorBase):
    __tablename__='readings'
    __table_args__=(UniqueConstraint('project_id','sensor_id','measured_at',name='uq_sensor_time'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True)
    measured_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),primary_key=True)
    project_id:Mapped[str]=mapped_column(String(36),index=True)
    sensor_id:Mapped[str]=mapped_column(String(80))
    payload:Mapped[dict]=mapped_column(JSON)

def engine(url):
    e=create_engine(url,connect_args={'check_same_thread':False,'timeout':30} if url.startswith('sqlite') else {},pool_pre_ping=True)
    if url.startswith('sqlite'):
        with e.connect() as c:c.execute(text('PRAGMA journal_mode=WAL'))
    return e

class Store:
    def __init__(self,url=None,timeseries_url=None):
        url=url or os.getenv('DATABASE_URL',f'sqlite:///{DATA / "campus.db"}')
        self.engine=engine(url)
        ts=timeseries_url or os.getenv('TIMESERIES_URL')
        self.sensor_engine=engine(ts) if ts else self.engine
        Base.metadata.create_all(self.engine);SensorBase.metadata.create_all(self.sensor_engine)
        self.postgis=False
        if self.engine.dialect.name=='postgresql' and os.getenv('ENABLE_POSTGIS')=='1':
            with self.engine.begin() as c:
                c.execute(text('CREATE EXTENSION IF NOT EXISTS postgis'))
                c.execute(text('ALTER TABLE projects ADD COLUMN IF NOT EXISTS location geometry(Point,4326)'))
            self.postgis=True
        if ts and self.sensor_engine.dialect.name=='postgresql' and os.getenv('ENABLE_TIMESCALE')=='1':
            with self.sensor_engine.begin() as c:
                c.execute(text('CREATE EXTENSION IF NOT EXISTS timescaledb'))
                c.execute(text("SELECT create_hypertable('readings','measured_at',if_not_exists=>TRUE)"))

    def create_project(self,payload):
        ident=uid()
        with Session(self.engine) as s:
            s.add(Project(id=ident,payload=payload));s.commit()
            if self.postgis:
                s.execute(text('UPDATE projects SET location=ST_SetSRID(ST_MakePoint(:lon,:lat),4326) WHERE id=:id'),{'id':ident,'lon':payload['longitude'],'lat':payload['latitude']});s.commit()
        return self.get_project(ident)

    def get_project(self,ident):
        with Session(self.engine) as s:
            p=s.get(Project,ident)
            if not p:return None
            latest=s.scalar(select(Job).where(Job.project_id==ident).order_by(Job.created_at.desc()).limit(1))
            return {'id':p.id,'created_at':p.created_at.isoformat(),'input':p.payload,'selected':p.selected,'latest_job_id':latest.id if latest else None}

    def list_projects(self):
        with Session(self.engine) as s:ids=list(s.scalars(select(Project.id).order_by(Project.created_at.desc()).limit(100)))
        return [self.get_project(i) for i in ids]

    def create_job(self,project_id,priority):
        ident=uid()
        with Session(self.engine) as s:
            s.add(Job(id=ident,project_id=project_id,priority=priority))
            s.add(Event(id=uid(),job_id=ident,stage='queued',message='분석 요청 접수'));s.commit()
        return ident

    def get_job(self,ident):
        with Session(self.engine) as s:
            j=s.get(Job,ident)
            if not j:return None
            # Worker hard-stop: a stale running job must not poll forever.
            updated=j.updated_at.replace(tzinfo=timezone.utc) if j.updated_at.tzinfo is None else j.updated_at
            if j.status=='running' and utcnow()-updated>timedelta(minutes=15):
                j.status='failed';j.stage='failed';j.error='작업 응답이 15분 동안 없습니다. 다시 분석해 주세요.'
                s.add(Event(id=uid(),job_id=ident,stage='failed',message=j.error));s.commit()
            events=s.scalars(select(Event).where(Event.job_id==ident).order_by(Event.created_at)).all()
            return {'id':j.id,'project_id':j.project_id,'status':j.status,'stage':j.stage,'progress':j.progress,'priority':j.priority,'created_at':j.created_at.isoformat(),'updated_at':j.updated_at.isoformat(),'result':j.result,'error':j.error,'artifact':j.artifact,'events':[{'stage':e.stage,'message':e.message,'at':e.created_at.isoformat()} for e in events]}

    def claim(self,ident):
        with self.engine.begin() as c:
            r=c.execute(update(Job).where(Job.id==ident,Job.status=='queued').values(status='running',updated_at=utcnow()))
            return r.rowcount==1

    def progress(self,ident,stage,progress,message):
        with Session(self.engine) as s:
            s.execute(update(Job).where(Job.id==ident).values(stage=stage,progress=progress,updated_at=utcnow()))
            s.add(Event(id=uid(),job_id=ident,stage=stage,message=message));s.commit()

    def finish(self,ident,result,artifact):
        with Session(self.engine) as s:
            s.execute(update(Job).where(Job.id==ident,Job.status=='running').values(status='succeeded',stage='complete',progress=100,result=result,artifact=artifact,updated_at=utcnow()))
            s.add(Event(id=uid(),job_id=ident,stage='complete',message='결과 저장 완료'));s.commit()

    def fail(self,ident,message):
        with Session(self.engine) as s:
            s.execute(update(Job).where(Job.id==ident).values(status='failed',stage='failed',error=message[:1000],updated_at=utcnow()))
            s.add(Event(id=uid(),job_id=ident,stage='failed',message=message[:500]));s.commit()

    def recover_local(self):
        with Session(self.engine) as s:
            running=list(s.scalars(select(Job.id).where(Job.status=='running')))
            queued=list(s.scalars(select(Job.id).where(Job.status=='queued')))
        for ident in running:self.fail(ident,'서버 종료로 분석이 중단되었습니다. 다시 분석해 주세요.')
        return queued

    def select(self,project_id,job_id,candidate_id):
        with Session(self.engine) as s:
            p=s.get(Project,project_id);p.selected={'job_id':job_id,'candidate_id':candidate_id,'at':utcnow().isoformat()};s.commit()

    def add_reading(self,project_id,reading):
        data=reading.model_dump(mode='json');ident=uid()
        try:
            with Session(self.sensor_engine) as s:
                s.add(Reading(id=ident,project_id=project_id,sensor_id=reading.sensor_id,measured_at=reading.measured_at,payload=data));s.commit()
        except IntegrityError:return None
        return {'id':ident,**data}

    def readings(self,project_id):
        with Session(self.sensor_engine) as s:
            rows=s.scalars(select(Reading).where(Reading.project_id==project_id).order_by(Reading.measured_at.desc()).limit(240)).all()
            return [{'id':r.id,**r.payload} for r in rows]
