"""Execute com: python -m app.jobs collect | digest (via cron externo)."""
import argparse
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.main import SessionLocal, init_db, Company, Opportunity, Match, Dispatch, User, score_opportunity, active_user
from app.services import collect_pncp, send_whatsapp
import os

TZ = ZoneInfo("America/Cuiaba")


def collect():
    init_db()
    opportunities = collect_pncp()
    with SessionLocal() as db:
        inserted = 0
        for item in opportunities:
            if db.get(Opportunity, item["ref"]):
                continue
            db.add(Opportunity(**item))
            inserted += 1
        db.commit()
        companies = db.scalars(select(Company)).all()
        for company in companies:
            for opp in db.scalars(select(Opportunity)).all():
                score = score_opportunity(company, opp)
                if score < 40:
                    continue
                existing = db.scalar(select(Match).where(Match.company_id==company.id,Match.opportunity_ref==opp.ref))
                if not existing:
                    db.add(Match(company_id=company.id, opportunity_ref=opp.ref,score=score))
        db.commit()
        return {"received":len(opportunities),"inserted":inserted}


def digest():
    init_db()
    today = datetime.now(TZ).date().isoformat()
    since = (datetime.now(TZ).date()-timedelta(days=1)).isoformat()
    base = os.getenv("BASE_URL","http://localhost:8000").rstrip("/")
    sent = 0
    with SessionLocal() as db:
        for company in db.scalars(select(Company)).all():
            user = db.get(User,company.user_id)
            if not user or not active_user(user) or not company.opt_in or not company.phone:
                continue
            if db.scalar(select(Dispatch).where(Dispatch.company_id==company.id,Dispatch.day==today)):
                continue
            matches = db.scalars(select(Match).where(Match.company_id==company.id,
                           Match.score >= company.min_score)).all()
            count = sum(1 for match in matches if (opp:=db.get(Opportunity,match.opportunity_ref))
                        and opp.published >= since and (not opp.deadline or opp.deadline >= today))
            if not count:
                continue
            # Só registrar após confirmação da API. Reexecuções são idempotentes pelo dia.
            try:
                result = send_whatsapp(company.phone,company.name,count,base+"/dashboard")
            except Exception as error:
                print("Erro de envio para empresa",company.id, str(error))
                continue
            db.add(Dispatch(company_id=company.id,day=today,
                            external_id=(result.get("messages") or [{}])[0].get("id","")))
            db.commit()
            sent += 1
    return {"sent":sent}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation",choices=["collect","digest"])
    args = parser.parse_args()
    print(collect() if args.operation=="collect" else digest())
