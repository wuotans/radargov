"""Integrações externas. Credenciais são configuradas exclusivamente por ambiente."""
import os
from datetime import date, timedelta
from decimal import Decimal
import httpx
import re

PNCP = os.getenv("PNCP_BASE_URL", "https://pncp.gov.br/api/consulta/v1").rstrip("/")


def clean_cnpj(value: str) -> str:
    return "".join(c for c in value if c.isdigit())


def cnpj_valid(value: str) -> bool:
    d = clean_cnpj(value)
    if len(d) != 14 or len(set(d)) == 1:
        return False
    for size in (12, 13):
        weights = ([5,4,3,2,9,8,7,6,5,4,3,2] if size == 12 else [6,5,4,3,2,9,8,7,6,5,4,3,2])
        digit = (sum(int(n)*w for n,w in zip(d[:size], weights)) * 10) % 11
        if (0 if digit == 10 else digit) != int(d[size]):
            return False
    return True


def get_cnpj(cnpj: str) -> dict:
    if not cnpj_valid(cnpj):
        raise ValueError("CNPJ inválido")
    with httpx.Client(timeout=12) as client:
        response = client.get("https://brasilapi.com.br/api/cnpj/v1/" + clean_cnpj(cnpj))
        response.raise_for_status()
        data = response.json()
    return {"name": data.get("razao_social",""), "uf": data.get("uf",""),
            "city": data.get("municipio",""), "cnae": str(data.get("cnae_fiscal",""))}


def pncp_link(ref: str) -> str:
    match = re.fullmatch(r"(\d{14})-\d+-(\d+)/(\d{4})",ref)
    if not match:
        return "https://pncp.gov.br/app/editais"
    cnpj, seq, year = match.groups()
    return f"https://pncp.gov.br/app/editais/{cnpj}/{year}/{seq}"


def collect_pncp(days: int = 2, max_pages: int = 10) -> list[dict]:
    """PNCP consulta pública; limites por execução previnem varreduras acidentais."""
    today = date.today()
    found = {}
    modalities = [int(x) for x in os.getenv("PNCP_MODALITIES", "6,4,8,9").split(",") if x.strip().isdigit()]
    with httpx.Client(timeout=25, follow_redirects=True, headers={"User-Agent":"RadarGov/1.0"}) as client:
        for modality in modalities:
            for page in range(1, max_pages + 1):
                params = {"dataInicial":(today-timedelta(days=days)).strftime("%Y%m%d"),
                          "dataFinal":today.strftime("%Y%m%d"),
                          "codigoModalidadeContratacao":modality, "pagina":page,"tamanhoPagina":50}
                response = client.get(PNCP + "/contratacoes/publicacao", params=params)
                if response.status_code in (404, 204):
                    break
                response.raise_for_status()
                payload = response.json()
                rows = payload.get("data", []) if isinstance(payload, dict) else []
                for row in rows:
                    ref = row.get("numeroControlePNCP")
                    if not ref:
                        continue
                    org = row.get("orgaoEntidade") or {}
                    unit = row.get("unidadeOrgao") or {}
                    found[ref] = {
                        "ref":ref, "title":(row.get("objetoCompra") or "Objeto não informado")[:1500],
                        "agency":(org.get("razaoSocial") or "Órgão não informado")[:255],
                        "uf":(unit.get("ufSigla") or "")[:2].upper(),
                        "city":(unit.get("municipioNome") or "")[:150],
                        "published":str(row.get("dataPublicacaoPncp") or "")[:10],
                        "deadline":str(row.get("dataEncerramentoProposta") or "")[:10],
                        "value":float(row.get("valorTotalEstimado") or 0),
                        "modality":(row.get("modalidadeNome") or "")[:120],
                        "url":pncp_link(ref),
                    }
                if not rows or page >= int(payload.get("totalPaginas") or 1):
                    break
    return list(found.values())


def asaas_request(method: str, path: str, payload: dict) -> dict:
    token = os.getenv("ASAAS_API_KEY", "")
    if not token:
        raise RuntimeError("ASAAS_API_KEY ausente")
    base = os.getenv("ASAAS_BASE_URL", "https://api-sandbox.asaas.com/v3").rstrip("/")
    with httpx.Client(timeout=25) as client:
        request_args = {"json":payload} if method.upper() in ("POST","PUT","PATCH") else {}
        response = client.request(method, base + path,
            headers={"access_token":token,"Content-Type":"application/json","User-Agent":"RadarGov/1.0"},
            **request_args)
        response.raise_for_status()
        return response.json() if response.content else {}


def create_subscription(name: str, email: str, cnpj: str, plan: str) -> dict:
    amounts = {"essencial":39.90,"profissional":69.90,"empresarial":129.90}
    if plan not in amounts:
        raise ValueError("Plano inválido")
    customer = {"name":name,"email":email}
    if cnpj_valid(cnpj):
        customer["cpfCnpj"] = clean_cnpj(cnpj)
    result = asaas_request("POST","/customers",customer)
    sub = asaas_request("POST","/subscriptions",{
        "customer":result["id"], "billingType":"UNDEFINED","value":amounts[plan],
        "nextDueDate":(date.today()+timedelta(days=1)).isoformat(),
        "cycle":"MONTHLY","description":"RadarGov - Plano "+plan.title()})
    invoice_url = sub.get("invoiceUrl", "")
    try:
        payments = asaas_request("GET",f"/subscriptions/{sub['id']}/payments",{})
        invoices = payments.get("data") or []
        if invoices:
            invoice_url = invoices[0].get("invoiceUrl",invoice_url)
    except (httpx.HTTPError, KeyError):
        pass
    return {"customer":result["id"],"subscription":sub["id"],"invoice_url":invoice_url}


def send_whatsapp(phone: str, company: str, count: int, dashboard: str) -> dict:
    token = os.getenv("WHATSAPP_TOKEN","")
    number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID","")
    if not token or not number_id:
        raise RuntimeError("WhatsApp Cloud API não configurada")
    digits = "".join(c for c in phone if c.isdigit())
    if len(digits) not in (12,13) or not digits.startswith("55"):
        raise ValueError("Telefone deve estar no formato 55DDDNUMERO")
    template = os.getenv("WHATSAPP_TEMPLATE","radargov_resumo_diario")
    version = os.getenv("WHATSAPP_GRAPH_VERSION","v27.0")
    payload = {"messaging_product":"whatsapp","to":digits,"type":"template",
      "template":{"name":template,"language":{"code":"pt_BR"},
      "components":[{"type":"body","parameters":[
          {"type":"text","text":company[:60]},
          {"type":"text","text":str(count)},
          {"type":"text","text":dashboard[:250]}]}]}}
    with httpx.Client(timeout=25) as client:
        response = client.post(f"https://graph.facebook.com/{version}/{number_id}/messages",
                headers={"Authorization":"Bearer "+token},json=payload)
        response.raise_for_status()
        return response.json()


def gemini_summary(title: str, agency: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY","")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY ausente")
    model = os.getenv("GEMINI_MODEL","gemini-2.5-flash")
    prompt = ("Resuma objetivamente esta oportunidade do PNCP em português (até 100 palavras), "
              "sem inventar requisitos e deixando explícito que o edital deve ser consultado. "
              "Não presuma habilitação, documentação ou prazo além dos dados apresentados. "
              f"Órgão: {agency}. Objeto: {title}")
    with httpx.Client(timeout=40) as client:
        response = client.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
           headers={"x-goog-api-key":api_key}, json={"contents":[{"parts":[{"text":prompt}]}]})
        response.raise_for_status()
        data = response.json()
    return data["candidates"][0]["content"]["parts"][0]["text"][:2000]
