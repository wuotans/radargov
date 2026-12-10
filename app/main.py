"""RadarGov: monólito FastAPI. Execute com uvicorn app.main:app --reload."""
import os
import re
import hmac
import secrets
import time
import unicodedata
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import create_engine, Column, Integer, String, Boolean, Float, ForeignKey, UniqueConstraint, select, func, Text, delete
from sqlalchemy.orm import declarative_base, sessionmaker, Session
from sqlalchemy.exc import IntegrityError
from pwdlib import PasswordHash

from app.services import cnpj_valid, clean_cnpj, get_cnpj, create_subscription, gemini_summary, asaas_request

ROOT = Path(__file__).resolve().parent.parent
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./radargov.db")
CONNECT_ARGS = {"check_same_thread":False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=CONNECT_ARGS, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()
passwords = PasswordHash.recommended()
TZ = ZoneInfo("America/Cuiaba")
PLANS = {"essencial":39.90,"profissional":69.90,"empresarial":129.90}


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(140), nullable=False)
    email = Column(String(255), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), default="client", nullable=False)
    plan = Column(String(30), default="essencial", nullable=False)
    status = Column(String(30), default="trial", nullable=False)
    trial_until = Column(String(32), nullable=False)
    asaas_customer = Column(String(100), default="")
    asaas_subscription = Column(String(100), unique=True, nullable=True)
    active_company_id = Column(Integer, nullable=True)
    invoice_url = Column(Text, default="")
    created_at = Column(String(32), default=lambda:datetime.now(TZ).isoformat())


class Company(Base):
    __tablename__ = "companies"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    cnpj = Column(String(14), default="")
    cnae = Column(String(80), default="")
    uf = Column(String(2), default="")
    city = Column(String(140), default="")
    keywords = Column(Text, default="")
    phone = Column(String(20), default="")
    min_score = Column(Integer, default=65)
    opt_in = Column(Boolean, default=False)


class Opportunity(Base):
    __tablename__ = "opportunities"
    ref = Column(String(140), primary_key=True)
    title = Column(Text, nullable=False)
    agency = Column(String(255), default="")
    uf = Column(String(2), default="")
    city = Column(String(150), default="")
    published = Column(String(20), default="")
    deadline = Column(String(20), default="")
    value = Column(Float, default=0)
    modality = Column(String(120), default="")
    url = Column(Text, nullable=False)


class Match(Base):
    __tablename__ = "matches"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    opportunity_ref = Column(String(140), ForeignKey("opportunities.ref"), nullable=False)
    score = Column(Integer, nullable=False)
    favorite = Column(Boolean, default=False)
    summary = Column(Text, default="")
    __table_args__ = (UniqueConstraint("company_id","opportunity_ref"),)


class Dispatch(Base):
    __tablename__ = "dispatches"
    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    day = Column(String(10), nullable=False)
    external_id = Column(String(255), default="")
    __table_args__ = (UniqueConstraint("company_id","day"),)


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id = Column(String(150), primary_key=True)
    event_type = Column(String(100), nullable=False)
    created_at = Column(String(32), default=lambda:datetime.now(TZ).isoformat())


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    with SessionLocal() as db:
        yield db


def normal(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def score_opportunity(company, opp) -> int:
    """Heurística interpretável: relevância do objeto + localização; nunca chance de vitória."""
    hay = normal(opp.title)
    terms = [normal(s.strip()) for s in (company.keywords or "").split(",") if len(s.strip()) >= 3]
    if not terms:
        return 0
    matches = sum(1 for word in terms if word in hay)
    if matches == 0:
        return 0
    score = min(85, 45 + matches * 17)
    if company.uf and (company.uf.upper() == (opp.uf or "").upper()):
        score += 15
    return min(100,score)


def active_user(user: User) -> bool:
    if user.status == "active":
        return True
    return user.status == "trial" and user.trial_until >= datetime.now(TZ).date().isoformat()


def user_for(request: Request, db: Session):
    uid = request.session.get("uid")
    return db.get(User, uid) if isinstance(uid, int) else None


def csrf_for(request: Request):
    if not request.session.get("csrf"):
        request.session["csrf"] = secrets.token_urlsafe(32)
    return request.session["csrf"]


def check_csrf(request: Request, value: str):
    expected = request.session.get("csrf","")
    if not expected or not hmac.compare_digest(expected,value):
        raise HTTPException(403,"Token de formulário inválido")


def redirect(url: str):
    return RedirectResponse(url,status_code=303)


def authenticated(request: Request, db: Session) -> User:
    user = user_for(request,db)
    if not user:
        raise HTTPException(401,"Faça login para continuar")
    return user


def owner_company(user: User, db: Session) -> Optional[Company]:
    if user.active_company_id:
        item=db.get(Company,user.active_company_id)
        if item and item.user_id==user.id:
            return item
    return db.scalar(select(Company).where(Company.user_id==user.id).order_by(Company.id))


def local_currency(n):
    return "R$ " + f"{n:,.2f}".replace(",","X").replace(".",",").replace("X",".")


def render(request: Request, filename: str, db: Session, **values):
    user = user_for(request,db)
    context = {"request":request,"user":user,"csrf":csrf_for(request),
               "company":owner_company(user,db) if user else None,
               "currency":local_currency,"plans":PLANS,**values}
    return templates.TemplateResponse(request,filename,context)


def allowed_opportunity(user: User, ref: str, db: Session):
    company = owner_company(user,db)
    if not company:
        raise HTTPException(404,"Empresa não cadastrada")
    match = db.scalar(select(Match).where(Match.company_id==company.id,Match.opportunity_ref==ref))
    if not match:
        raise HTTPException(404,"Oportunidade não encontrada")
    opp = db.get(Opportunity,ref)
    return company, match, opp


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.getenv("SESSION_SECRET") or os.getenv("SESSION_SECRET","").startswith("REPLACE_"):
        raise RuntimeError("Configure SESSION_SECRET seguro no arquivo .env / ambiente")
    init_db()
    yield


app = FastAPI(title="RadarGov",lifespan=lifespan)
app.add_middleware(SessionMiddleware,secret_key=os.getenv("SESSION_SECRET","unsafe-only-before-start"),
  same_site="lax",https_only=os.getenv("COOKIE_SECURE","false").lower()=="true",max_age=86400*14)
app.mount("/static",StaticFiles(directory=ROOT/"static"),name="static")
templates = Jinja2Templates(directory=str(ROOT/"templates"))
FAILS = {}


def throttle(request: Request):
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    failures = [t for t in FAILS.get(ip,[]) if now-t < 900]
    FAILS[ip] = failures
    if len(failures) >= 15:
        raise HTTPException(429,"Muitas tentativas. Tente novamente mais tarde.")
    return ip


@app.get("/",response_class=HTMLResponse)
def home(request: Request, db: Session=Depends(get_db)):
    return render(request,"home.html",db)


@app.get("/health")
def health():
    return {"status":"ok"}


@app.get("/entrar",response_class=HTMLResponse)
def login_page(request: Request, db: Session=Depends(get_db)):
    return render(request,"auth.html",db,mode="login",error="")


@app.post("/entrar")
def login(request: Request, email: str=Form(...), password: str=Form(...),
          csrf: str=Form(...), db: Session=Depends(get_db)):
    check_csrf(request,csrf)
    ip=throttle(request)
    user = db.scalar(select(User).where(User.email==email.lower().strip()))
    if not user or not passwords.verify(password,user.password_hash):
        FAILS[ip].append(time.time())
        return render(request,"auth.html",db,mode="login",error="E-mail ou senha incorretos")
    request.session.clear()
    request.session["uid"] = user.id
    return redirect("/dashboard")


@app.get("/cadastro",response_class=HTMLResponse)
def signup_page(request: Request, db: Session=Depends(get_db)):
    return render(request,"auth.html",db,mode="signup",error="")


@app.post("/cadastro")
def signup(request: Request, name: str=Form(...), email: str=Form(...),
           password: str=Form(...), csrf: str=Form(...), db: Session=Depends(get_db)):
    check_csrf(request,csrf)
    ip=throttle(request)
    email=email.strip().lower()
    if len(name.strip()) < 2 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email) or len(password)<10:
        return render(request,"auth.html",db,mode="signup",error="Informe nome, e-mail válido e senha com 10 caracteres ou mais")
    if db.scalar(select(User).where(User.email==email)):
        FAILS[ip].append(time.time())
        return render(request,"auth.html",db,mode="signup",error="E-mail já cadastrado")
    user=User(name=name.strip()[:140],email=email,password_hash=passwords.hash(password),
         role="client",
         status="trial",trial_until=(datetime.now(TZ).date()+timedelta(days=7)).isoformat())
    db.add(user)
    db.commit()
    request.session.clear()
    request.session["uid"]=user.id
    return redirect("/configuracoes")


@app.post("/sair")
def logout(request: Request,csrf: str=Form(...)):
    check_csrf(request,csrf)
    request.session.clear()
    return redirect("/")


@app.get("/dashboard",response_class=HTMLResponse)
def dashboard(request: Request, favorited: bool=False, query: str="", db: Session=Depends(get_db)):
    user=authenticated(request,db)
    company=owner_company(user,db)
    items=[]
    if company:
        stmt = select(Match,Opportunity).join(Opportunity,Match.opportunity_ref==Opportunity.ref).where(
              Match.company_id==company.id, Match.score >= company.min_score)
        if favorited:
            stmt=stmt.where(Match.favorite.is_(True))
        stmt=stmt.order_by(Match.score.desc(),Opportunity.published.desc()).limit(250)
        for m,o in db.execute(stmt).all():
            if o.deadline and o.deadline < datetime.now(TZ).date().isoformat():
                continue
            if query and normal(query) not in normal(o.title+" "+o.agency):
                continue
            items.append((m,o))
    return render(request,"dashboard.html",db,items=items,query=query,
                  favorited=favorited,active=active_user(user))


@app.get("/oportunidade/{ref}",response_class=HTMLResponse)
def detail(request: Request,ref:str,db:Session=Depends(get_db)):
    user=authenticated(request,db)
    company, match, opp=allowed_opportunity(user,ref.replace("~","/"),db)
    if not active_user(user):
        return redirect("/planos")
    return render(request,"detail.html",db,match=match,opp=opp,active=active_user(user))


@app.post("/oportunidade/{ref}/favorito")
def favorite(request: Request,ref:str,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    _, match, _=allowed_opportunity(user,ref.replace("~","/"),db)
    match.favorite=not match.favorite
    db.commit()
    return redirect("/oportunidade/"+ref)


@app.post("/oportunidade/{ref}/resumir")
def analyze(request: Request,ref:str,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    if not active_user(user) or (user.status != "trial" and user.plan not in ("profissional","empresarial")):
        return redirect("/planos")
    _, match, opp=allowed_opportunity(user,ref.replace("~","/"),db)
    if not match.summary:
        try:
            match.summary=gemini_summary(opp.title,opp.agency)
            db.commit()
        except Exception:
            return redirect("/oportunidade/"+ref+"?ia=erro")
    return redirect("/oportunidade/"+ref)


@app.get("/configuracoes",response_class=HTMLResponse)
def settings(request: Request,db:Session=Depends(get_db)):
    user=authenticated(request,db)
    return render(request,"settings.html",db,error="",success="")


@app.post("/configuracoes")
def save_settings(request: Request, csrf:str=Form(...),company_name:str=Form(...),
      cnpj:str=Form(""),cnae:str=Form(""),keywords:str=Form(""),uf:str=Form(""),city:str=Form(""),
      phone:str=Form(""),min_score:int=Form(65),opt_in:bool=Form(False),
      db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    company=owner_company(user,db)
    digits=clean_cnpj(cnpj)
    if digits and not cnpj_valid(digits):
        return render(request,"settings.html",db,error="CNPJ inválido",success="")
    if not 0 <= min_score <= 100 or len(company_name.strip())<2:
        return render(request,"settings.html",db,error="Verifique o nome e o limiar de relevância",success="")
    phone="".join(ch for ch in phone if ch.isdigit())
    if opt_in and (len(phone) not in (12,13) or not phone.startswith("55")):
        return render(request,"settings.html",db,error="Para receber alertas, informe WhatsApp com DDI 55",success="")
    created_new = company is None
    if not company:
        company=Company(user_id=user.id,name=company_name.strip()[:255])
        db.add(company)
    company.name=company_name.strip()[:255]
    company.cnpj=digits
    company.cnae=cnae.strip()[:80]
    company.keywords=keywords[:1500]
    company.uf=uf.strip().upper()[:2]
    company.city=city.strip()[:140]
    company.phone=phone
    company.min_score=min_score
    company.opt_in=opt_in
    db.commit()
    if created_new:
        user.active_company_id = company.id
        db.commit()
    # Recalcula correspondências já coletadas ao atualizar os filtros.
    for opp in db.scalars(select(Opportunity)).all():
        score=score_opportunity(company,opp)
        existing=db.scalar(select(Match).where(Match.company_id==company.id,
                                            Match.opportunity_ref==opp.ref))
        if existing:
            existing.score=score
        elif score>0:
            db.add(Match(company_id=company.id,opportunity_ref=opp.ref,score=score))
    db.commit()
    return render(request,"settings.html",db,error="",success="Preferências salvas e oportunidades reclassificadas")


@app.get("/empresas",response_class=HTMLResponse)
def list_companies(request:Request,db:Session=Depends(get_db)):
    user=authenticated(request,db)
    companies=db.scalars(select(Company).where(Company.user_id==user.id).order_by(Company.id)).all()
    limit = 5 if user.plan=="empresarial" and active_user(user) else 1
    return render(request,"companies.html",db,companies=companies,limit=limit,error="")


@app.post("/empresas/nova")
def new_company(request:Request,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    limit = 5 if user.plan=="empresarial" and active_user(user) else 1
    companies=db.scalars(select(Company).where(Company.user_id==user.id)).all()
    if len(companies)>=limit:
        return render(request,"companies.html",db,companies=companies,limit=limit,
                      error="O limite do seu plano foi atingido. Faça upgrade para incluir até cinco empresas.")
    item=Company(user_id=user.id,name="Nova empresa",keywords="",min_score=65)
    db.add(item)
    db.flush()
    user.active_company_id=item.id
    db.commit()
    return redirect("/configuracoes")


@app.post("/empresas/{company_id}/selecionar")
def select_company(request:Request,company_id:int,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    item=db.get(Company,company_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404,"Empresa não encontrada")
    user.active_company_id=item.id
    db.commit()
    return redirect("/dashboard")


@app.post("/empresas/{company_id}/excluir")
def delete_company(request:Request,company_id:int,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    item=db.get(Company,company_id)
    if not item or item.user_id != user.id:
        raise HTTPException(404,"Empresa não encontrada")
    db.execute(delete(Match).where(Match.company_id==item.id))
    db.execute(delete(Dispatch).where(Dispatch.company_id==item.id))
    db.delete(item)
    db.flush()
    if user.active_company_id==company_id:
        next_company=db.scalar(select(Company).where(Company.user_id==user.id).order_by(Company.id))
        user.active_company_id=next_company.id if next_company else None
    db.commit()
    return redirect("/empresas")


@app.post("/api/cnpj")
def lookup_cnpj(request:Request,csrf:str=Form(...),cnpj:str=Form(...),
                db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    authenticated(request,db)
    try:
        return get_cnpj(cnpj)
    except Exception:
        return JSONResponse({"error":"Não foi possível consultar o CNPJ"},status_code=422)


@app.get("/planos",response_class=HTMLResponse)
def pricing(request:Request,db:Session=Depends(get_db)):
    user = user_for(request,db)
    if user and user.asaas_subscription and user.status == "pending" and not user.invoice_url:
        try:
            payments = asaas_request("GET",f"/subscriptions/{user.asaas_subscription}/payments",{})
            items = payments.get("data") or []
            if items and items[0].get("invoiceUrl"):
                user.invoice_url = items[0]["invoiceUrl"]
                db.commit()
        except Exception:
            pass
    return render(request,"pricing.html",db,error="")


@app.post("/assinar")
def subscribe(request:Request,csrf:str=Form(...),plan:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    company=owner_company(user,db)
    if not company:
        return redirect("/configuracoes")
    if plan not in PLANS:
        raise HTTPException(422,"Plano inválido")
    if user.asaas_subscription:
        return redirect("/planos?status=existente")
    try:
        result=create_subscription(company.name,user.email,company.cnpj or "",plan)
    except Exception:
        return render(request,"pricing.html",db,error="Integração de cobrança indisponível; confira a configuração do Asaas")
    user.plan=plan
    user.asaas_customer=result["customer"]
    user.asaas_subscription=result["subscription"]
    user.invoice_url=result.get("invoice_url","")
    user.status="pending" # Só o webhook autenticado ativa o plano.
    db.commit()
    return redirect("/planos?status=aguardando")


@app.post("/cancelar-assinatura")
def cancel_subscription(request:Request,csrf:str=Form(...),db:Session=Depends(get_db)):
    check_csrf(request,csrf)
    user=authenticated(request,db)
    if not user.asaas_subscription:
        return redirect("/planos")
    try:
        asaas_request("DELETE",f"/subscriptions/{user.asaas_subscription}",{})
    except Exception:
        return render(request,"pricing.html",db,error="Não foi possível cancelar pelo Asaas. Tente novamente ou solicite suporte.")
    user.status="canceled"
    user.asaas_subscription=None
    user.invoice_url=""
    db.commit()
    return redirect("/planos?status=cancelado")


@app.get("/privacidade",response_class=HTMLResponse)
def privacy(request:Request,db:Session=Depends(get_db)):
    return render(request,"legal.html",db,page="privacidade")


@app.get("/termos",response_class=HTMLResponse)
def terms(request:Request,db:Session=Depends(get_db)):
    return render(request,"legal.html",db,page="termos")


@app.post("/webhooks/asaas")
async def asaas_webhook(request:Request,db:Session=Depends(get_db)):
    secret=os.getenv("ASAAS_WEBHOOK_TOKEN","")
    received=request.headers.get("asaas-access-token","")
    if not secret or not hmac.compare_digest(secret,received):
        raise HTTPException(401,"Webhook não autorizado")
    data=await request.json()
    event_id=str(data.get("id") or "")[:150]
    event=str(data.get("event") or "")
    if not event_id or not event:
        raise HTTPException(422,"Evento inválido")
    if db.get(PaymentEvent,event_id):
        return {"received":True}
    payment=data.get("payment") or {}
    sub_id=payment.get("subscription") or (data.get("subscription") or {}).get("id")
    user=db.scalar(select(User).where(User.asaas_subscription==sub_id)) if sub_id else None
    if user:
        if event in ("PAYMENT_RECEIVED","PAYMENT_CONFIRMED"):
            user.status="active"
        elif event in ("PAYMENT_OVERDUE","PAYMENT_REFUNDED"):
            user.status="past_due"
        elif event in ("SUBSCRIPTION_DELETED","SUBSCRIPTION_INACTIVATED"):
            user.status="canceled"
    db.add(PaymentEvent(id=event_id,event_type=event))
    db.commit()
    return {"received":True}


@app.get("/admin",response_class=HTMLResponse)
def admin(request:Request,db:Session=Depends(get_db)):
    user=authenticated(request,db)
    if user.role!="admin":
        raise HTTPException(403,"Acesso restrito")
    users=db.scalar(select(func.count()).select_from(User)) or 0
    opportunities=db.scalar(select(func.count()).select_from(Opportunity)) or 0
    matches=db.scalar(select(func.count()).select_from(Match)) or 0
    sends=db.scalar(select(func.count()).select_from(Dispatch)) or 0
    return render(request,"admin.html",db,users=users,opportunities=opportunities,
                  matches=matches,sends=sends,
                  recent=db.scalars(select(User).order_by(User.id.desc()).limit(30)).all())
