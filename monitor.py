import json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

PARES = ["USD/BRL", "EUR/USD", "GBP/USD", "USD/JPY",
         "USD/CHF", "AUD/USD", "USD/CAD", "NZD/USD"]

def segredo(nome, padrao):
    achado = re.search(padrao, os.environ.get(nome, ""))
    if not achado:
        sys.exit(f"ERRO: confira o segredo {nome}.")
    return achado.group(0)

TOKEN = segredo("TELEGRAM_TOKEN", r"\d{6,}:[\w-]{30,}")
CHAT_ID = segredo("TELEGRAM_CHAT_ID", r"-?\d{5,}")
CHAVE = segredo("TWELVEDATA_KEY", r"[A-Za-z0-9]{20,}")

def baixar(url, dados=None):
    try:
        with urllib.request.urlopen(url, dados, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)

def buscar():
    q = urllib.parse.urlencode({"symbol": ",".join(PARES), "interval": "5min",
                                "outputsize": 1, "timezone": "UTC", "apikey": CHAVE})
    resposta = baixar("https://api.twelvedata.com/time_series?" + q)
    if resposta.get("status") == "error":
        sys.exit("ERRO Twelve Data: " + resposta.get("message", "desconhecido"))
    return resposta

def montar(resposta, agora):
    linhas = ["📊 FOREX AI MONITOR", "Dados REAIS (Twelve Data)", ""]
    validos = 0
    for par in PARES:
        item = resposta.get(par, {})
        if not item.get("values"):
            linhas.append(f"❌ {par}: {item.get('message', 'sem dados')}")
            continue
        vela = item["values"][0]
        hora = datetime.strptime(vela["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        casas = 3 if par == "USD/JPY" else 4 if par == "USD/BRL" else 5
        brasilia = hora - timedelta(hours=3)
        aviso = " ⚠️ antigo" if agora - hora > timedelta(minutes=30) else ""
        estrela = "⭐ " if par == "USD/BRL" else ""
        linhas.append(f"{estrela}{par}: {float(vela['close']):.{casas}f} ({brasilia:%d/%m %H:%M}){aviso}")
        validos += 1
    linhas += ["", "Horário de Brasília. Apenas para estudo, não é recomendação."]
    return "\n".join(linhas), validos

texto, validos = montar(buscar(), datetime.now(timezone.utc))
envio = baixar(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
               urllib.parse.urlencode({"chat_id": CHAT_ID, "text": texto}).encode())
if not envio.get("ok"):
    sys.exit("ERRO Telegram: " + str(envio.get("description")))
if not validos:
    sys.exit("ERRO: nenhuma cotação recebida (veja a mensagem no Telegram).")
print("Mensagem enviada!")
