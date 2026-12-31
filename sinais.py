import json, os, re, sys, urllib.parse, urllib.request
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from statistics import mean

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
        with urllib.request.urlopen(url, dados, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)

def ema(v, n):
    saida = [None] * (n - 1) + [mean(v[:n])]
    for x in v[n:]:
        saida.append(saida[-1] + (x - saida[-1]) * 2 / (n + 1))
    return saida

def rsi(c, n=14):
    dif = [b - a for a, b in zip(c, c[1:])]
    g = mean(max(x, 0) for x in dif[:n])
    p = mean(max(-x, 0) for x in dif[:n])
    saida = [None] * n
    for x in [0] + dif[n:]:
        if len(saida) > n:
            g = (g * (n - 1) + max(x, 0)) / n
            p = (p * (n - 1) + max(-x, 0)) / n
        saida.append(100 - 100 / (1 + g / p) if p else (100 if g else 50))
    return saida

def direcao(velas, minutos):
    """Alta (+1) ou baixa (-1) em cada vela maior já fechada."""
    tam, blocos = minutos * 60, {}
    for t, fim in velas:
        blocos[t - t % tam] = fim
    c = list(blocos.values())
    rapida, lenta = ema(c, 9), ema(c, 21)
    fins = [t + tam for t in blocos]
    lados = [0 if b is None else (1 if a > b else -1) for a, b in zip(rapida, lenta)]
    return fins, lados

def em(serie, momento):
    fins, lados = serie
    i = bisect_right(fins, momento) - 1
    return lados[i] if i >= 0 else 0

def analisar(velas):
    c = [v[1] for v in velas]
    e9, e21, forca = ema(c, 9), ema(c, 21), rsi(c)
    macd = [a - b for a, b in zip(ema(c, 12)[25:], ema(c, 26)[25:])]
    hist = [None] * 33 + [a - b for a, b in zip(macd[8:], ema(macd, 9)[8:])]
    m15, h1 = direcao(velas, 15), direcao(velas, 60)

    def sinal(i):
        momento = velas[i][0] + 300
        a, b = em(m15, momento), em(h1, momento)
        if e9[i] > e21[i] and hist[i] > 0 and 50 <= forca[i] <= 70 and a == b == 1:
            return 1
        if e9[i] < e21[i] and hist[i] < 0 and 30 <= forca[i] <= 50 and a == b == -1:
            return -1
        return 0

    # Teste no passado: o preço foi para o lado do sinal 10 minutos depois?
    preco_em = dict(velas)
    acertos = total = 0
    for i in range(300, len(velas)):
        t = velas[i][0]
        if (t + 300) % 600 or t + 600 not in preco_em:
            continue
        lado, variacao = sinal(i), preco_em[t + 600] - c[i]
        if lado and variacao:
            total += 1
            acertos += (variacao > 0) == (lado > 0)
    return sinal(len(velas) - 1), forca[-1], acertos, total

consulta = urllib.parse.urlencode({"symbol": ",".join(PARES), "interval": "5min",
                                   "outputsize": 2000, "timezone": "UTC", "apikey": CHAVE})
dados = baixar("https://api.twelvedata.com/time_series?" + consulta)
if dados.get("status") == "error":
    sys.exit("ERRO Twelve Data: " + dados.get("message", "desconhecido"))

agora = datetime.now(timezone.utc).timestamp()
linhas, soma_a, soma_t, ativos = [], 0, 0, 0
for par in PARES:
    nome = ("⭐ " if par == "USD/BRL" else "") + par
    velas = []
    for v in sorted(dados.get(par, {}).get("values", []), key=lambda x: x["datetime"]):
        hora = datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        t = int(hora.timestamp())
        if t + 300 <= agora:
            velas.append((t, float(v["close"])))
    if len(velas) < 600:
        linhas.append(f"{nome}: ❌ sem dados suficientes")
        continue
    lado, forca, a, n = analisar(velas)
    soma_a, soma_t = soma_a + a, soma_t + n
    casas = 3 if par == "USD/JPY" else 4 if par == "USD/BRL" else 5
    if agora - (velas[-1][0] + 300) > 1200:
        acao = "⏸ PARADO (cotação antiga)"
    else:
        ativos += 1
        acao = {1: "🟢 COMPRAR", -1: "🔴 VENDER", 0: "⚪ ESPERAR"}[lado]
    taxa = f"{100 * a / n:.0f}% de {n}" if n else "sem histórico"
    linhas.append(f"{acao}  {nome}  {velas[-1][1]:.{casas}f}\n     RSI {forca:.0f} | acerto passado: {taxa}")

if not ativos and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
    sys.exit(0)
hora = datetime.now(timezone.utc) - timedelta(hours=3)
geral = f"{100 * soma_a / soma_t:.1f}%" if soma_t else "sem histórico"
texto = (f"🚦 SINAIS {hora:%d/%m %H:%M}\n\n" + "\n".join(linhas) +
         f"\n\n🎯 Acerto geral no passado (10 min): {geral}\n"
         "Perto de 50% é igual a cara ou coroa.\n"
         "Sinal de estudo, não é recomendação. Dados reais (Twelve Data).")
envio = baixar(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
               urllib.parse.urlencode({"chat_id": CHAT_ID, "text": texto}).encode())
if not envio.get("ok"):
    sys.exit("ERRO Telegram: " + str(envio.get("description")))
print("Sinais enviados!")
