import json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev

PARES = ["USD/BRL", "EUR/USD", "GBP/USD", "USD/JPY",
         "USD/CHF", "AUD/USD", "USD/CAD", "NZD/USD"]
TEMPOS = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}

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
        with urllib.request.urlopen(url, dados, timeout=90) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)

def ler(valores):
    velas = []
    for v in sorted(valores, key=lambda x: x["datetime"]):
        hora = datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        velas.append((int(hora.timestamp()), float(v["high"]), float(v["low"]), float(v["close"])))
    return velas

def agrupar(velas, minutos, agora):
    """Junta velas de 5 minutos e mantém apenas as já fechadas."""
    tam, blocos = minutos * 60, {}
    for t, alta, baixa, fim in velas:
        ini = t - t % tam
        if ini + tam > agora:
            continue
        if ini in blocos:
            b = blocos[ini]
            blocos[ini] = (ini, max(b[1], alta), min(b[2], baixa), fim)
        else:
            blocos[ini] = (ini, alta, baixa, fim)
    return list(blocos.values())

def ema(v, n):
    saida, k = [mean(v[:n])], 2 / (n + 1)
    for x in v[n:]:
        saida.append(x * k + saida[-1] * (1 - k))
    return saida

def suavizar(v, n=14):
    saida = [mean(v[:n])]
    for x in v[n:]:
        saida.append((saida[-1] * (n - 1) + x) / n)
    return saida

def indicadores(barras):
    if len(barras) < 60:
        return None
    c = [b[3] for b in barras]
    dif = [b - a for a, b in zip(c, c[1:])]
    ganho = suavizar([max(x, 0) for x in dif])[-1]
    perda = suavizar([max(-x, 0) for x in dif])[-1]
    rsi = 100 - 100 / (1 + ganho / perda) if perda else (100 if ganho else 50)
    linha = [a - b for a, b in zip(ema(c, 12)[14:], ema(c, 26))]
    hist = [a - b for a, b in zip(linha[8:], ema(linha, 9))]
    macd = "+" if hist[-1] > 0 else "-"
    cruzou = (hist[-1] > 0) != (hist[-2] > 0)
    e9, e21, e50 = ema(c, 9)[-1], ema(c, 21)[-1], ema(c, 50)[-1]
    tendencia = "↗️ alta" if e9 > e21 > e50 else "↘️ baixa" if e9 < e21 < e50 else "➡️ lateral"
    meio, desvio = mean(c[-20:]), pstdev(c[-20:])
    sup, inf = meio + 2 * desvio, meio - 2 * desvio
    banda = "acima ⚠️" if c[-1] > sup else "abaixo ⚠️" if c[-1] < inf else "dentro"
    tr = [max(a[1] - a[2], abs(a[1] - p[3]), abs(a[2] - p[3])) for p, a in zip(barras, barras[1:])]
    atr = suavizar(tr)
    razao = atr[-1] / (mean(atr[-100:]) or 1)
    vol = "alta ⚠️" if razao > 1.5 else "baixa" if razao < 0.7 else "normal"
    return dict(rsi=rsi, macd=macd, cruzou=cruzou, e9=e9, e21=e21, e50=e50, tend=tendencia,
                sup=sup, inf=inf, banda=banda, vol=vol, atr=100 * atr[-1] / c[-1])

def niveis(barras, preco):
    fundos, topos = [], []
    for i in range(3, len(barras) - 3):
        trecho = barras[i - 3:i + 4]
        if barras[i][2] == min(b[2] for b in trecho):
            fundos.append(barras[i][2])
        if barras[i][1] == max(b[1] for b in trecho):
            topos.append(barras[i][1])
    return (max((x for x in fundos if x < preco), default=None),
            min((x for x in topos if x > preco), default=None))

def analisar(par, item, agora):
    casas = 3 if par == "USD/JPY" else 4 if par == "USD/BRL" else 5
    f = lambda x: "sem nível" if x is None else f"{x:.{casas}f}"
    nome = ("⭐ " if par == "USD/BRL" else "💱 ") + par
    if not item.get("values"):
        return f"{nome}\n❌ {item.get('message', 'sem dados')}", False
    velas = ler(item["values"])
    preco, ultima = velas[-1][3], velas[-1][0]
    aviso = " ⚠️ antigo" if agora - ultima > 1800 else ""
    hora = datetime.fromtimestamp(ultima, timezone.utc) - timedelta(hours=3)
    linhas = [f"{nome}: {f(preco)} ({hora:%d/%m %H:%M}){aviso}"]
    for rotulo, minutos in TEMPOS.items():
        d = indicadores(agrupar(velas, minutos, agora))
        if not d:
            linhas.append(f"{rotulo}: dados insuficientes")
            continue
        cruz = " cruzou!" if d["cruzou"] else ""
        rsi = f"{d['rsi']:.0f}" + (" ⚠️" if d["rsi"] >= 70 or d["rsi"] <= 30 else "")
        if par == "USD/BRL":
            linhas += [f"\n⏱ {rotulo} {d['tend']}",
                       f"RSI {rsi} | MACD {d['macd']}{cruz}",
                       f"EMA 9/21/50: {f(d['e9'])} / {f(d['e21'])} / {f(d['e50'])}",
                       f"Bollinger {f(d['inf'])} a {f(d['sup'])}: {d['banda']}",
                       f"Volatilidade {d['vol']} (ATR {d['atr']:.2f}%)"]
        else:
            linhas.append(f"{rotulo} {d['tend']} | RSI {rsi} | MACD {d['macd']}{cruz} | "
                          f"BB {d['banda']} | vol {d['vol']}")
    s, r = niveis(agrupar(velas, 60, agora), preco)
    linhas.append(f"Suporte {f(s)} | Resistência {f(r)}")
    return "\n".join(linhas), True

def enviar(texto):
    envio = baixar(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                   urllib.parse.urlencode({"chat_id": CHAT_ID, "text": texto[:4096]}).encode())
    if not envio.get("ok"):
        sys.exit("ERRO Telegram: " + str(envio.get("description")))

consulta = urllib.parse.urlencode({"symbol": ",".join(PARES), "interval": "5min",
                                   "outputsize": 5000, "timezone": "UTC", "apikey": CHAVE})
dados = baixar("https://api.twelvedata.com/time_series?" + consulta)
if dados.get("status") == "error":
    sys.exit("ERRO Twelve Data: " + dados.get("message", "desconhecido"))

agora = datetime.now(timezone.utc).timestamp()
res = [analisar(p, dados.get(p, {}), agora) for p in PARES]
rodape = "\n\nDados REAIS (Twelve Data), horário de Brasília. Estudo, não é recomendação."
enviar("📊 FOREX AI MONITOR\n\n" + res[0][0] + rodape)
enviar("📊 Outros pares\n\n" + "\n\n".join(t for t, _ in res[1:]) + rodape)
if not any(ok for _, ok in res):
    sys.exit("ERRO: nenhuma cotação recebida.")
print("Relatório enviado!")
