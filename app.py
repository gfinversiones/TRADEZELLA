"""
Diario de Trading estilo Tradezella — Streamlit
Ejecutar:  streamlit run app.py
"""
from __future__ import annotations

import calendar
import hmac
import io
import json
import os
import re
import time
import uuid
from datetime import date, datetime
from math import pi

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

import core

st.set_page_config(page_title="Diario de Trading", page_icon="📈", layout="wide")

GREEN, RED, PURPLE, GRAY = "#16a34a", "#dc2626", "#6d4aff", "#9ca3af"
GREEN_BG, RED_BG = "#e8f7ee", "#fdecec"

# ----------------------------------------------------------------------------
# Estilos
# ----------------------------------------------------------------------------
st.markdown(
    """
<style>
.block-container {padding-top: 4rem !important;}
/* Pestañas: más grandes, oscuras y legibles */
.stTabs [data-baseweb="tab-list"] {gap: 1.2rem;}
.stTabs [data-baseweb="tab"] p {font-size: 1.05rem !important; font-weight: 600 !important; color: #1f1f1f !important;}
/* Barra lateral: textos más oscuros */
[data-testid="stSidebar"] p, [data-testid="stSidebar"] small,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {color: #2b2b2b !important;}
.kpi {background:#fff;border:1px solid #ececf3;border-radius:14px;padding:14px 16px;
      display:flex;justify-content:space-between;align-items:center;min-height:104px;
      box-shadow:0 1px 2px rgba(16,24,40,.04);}
.kpi-label {color:#6b7280;font-size:.80rem;font-weight:500;}
.kpi-value {font-size:1.55rem;font-weight:700;line-height:1.3;}
.kpi-sub {color:#6b7280;font-size:.75rem;}
.badge {display:inline-block;border-radius:6px;padding:0 6px;font-size:.72rem;font-weight:600;margin-left:4px;}
.b-g {background:#dcfce7;color:#15803d;} .b-r {background:#fee2e2;color:#b91c1c;} .b-n {background:#eef0f4;color:#4b5563;}
.ratio-bar {display:flex;height:7px;border-radius:4px;overflow:hidden;width:120px;margin-top:6px;}
.panel-title {font-weight:600;font-size:.95rem;margin:2px 0 6px 2px;}

table.cal {width:100%;border-collapse:separate;border-spacing:6px;table-layout:fixed;}
table.cal th {color:#6b7280;font-weight:600;font-size:.8rem;text-align:center;padding:4px;
              background:#f3f4f8;border-radius:8px;}
table.cal td {height:96px;vertical-align:top;border-radius:10px;padding:6px 8px;
              border:1px solid #ececf3;background:#fafafc;font-size:.78rem;}
table.cal.compact td {height:74px;}
table.cal td.out {background:transparent;border:1px dashed #eceef3;color:#c4c7d0;}
table.cal td.win {background:#e8f7ee;border-color:#9fdcb7;}
table.cal td.loss {background:#fdecec;border-color:#f3b0b0;}
table.cal td.flat {background:#f1f2f6;border-color:#d7d9e0;}
table.cal td.week {background:#f5f3ff;border-color:#ddd6fe;}
table.cal .dnum {text-align:right;color:#6b7280;font-weight:600;}
table.cal .pnl {font-weight:700;font-size:1.0rem;text-align:center;margin-top:6px;}
table.cal .meta {text-align:center;color:#4b5563;}
.cal-head {display:flex;justify-content:space-between;align-items:baseline;margin:4px 2px 2px;}
.cal-title {font-weight:700;font-size:1.15rem;}
</style>
""",
    unsafe_allow_html=True,
)


# ----------------------------------------------------------------------------
# Helpers de formato
# ----------------------------------------------------------------------------
def money(v: float | None, signo: bool = False) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "—"
    s = "-" if v < 0 else ("+" if signo and v > 0 else "")
    return f"{s}${abs(v):,.2f}"


def short_money(v: float) -> str:
    a, s = abs(v), "-" if v < 0 else ""
    if a >= 1_000_000:
        return f"{s}${a / 1_000_000:.2f}M"
    if a >= 10_000:
        return f"{s}${a / 1000:.1f}K"
    return f"{s}${a:,.0f}" if a >= 1000 else f"{s}${a:,.2f}"


def ratio(v: float) -> str:
    return "∞" if np.isinf(v) else f"{v:.2f}"


def color_of(v: float) -> str:
    return GREEN if v > 0 else RED if v < 0 else "#374151"


def color_pnl(v):
    if isinstance(v, (int, float)) and not pd.isna(v):
        return f"color: {GREEN}" if v > 0 else f"color: {RED}" if v < 0 else ""
    return ""


def donut_svg(win: int, loss: int) -> str:
    r, c = 24, 2 * pi * 24
    tot = win + loss
    if tot == 0:
        return f'<svg width="64" height="64" viewBox="0 0 64 64"><circle cx="32" cy="32" r="{r}" fill="none" stroke="{GRAY}" stroke-width="8"/></svg>'
    g = c * win / tot
    return (
        f'<svg width="64" height="64" viewBox="0 0 64 64">'
        f'<circle cx="32" cy="32" r="{r}" fill="none" stroke="{RED}" stroke-width="8"/>'
        f'<circle cx="32" cy="32" r="{r}" fill="none" stroke="{GREEN}" stroke-width="8" '
        f'stroke-dasharray="{g:.2f} {c:.2f}" transform="rotate(-90 32 32)"/></svg>'
    )


def gauge_svg(frac: float) -> str:
    L = pi * 28
    return (
        f'<svg width="76" height="46" viewBox="0 0 72 44">'
        f'<path d="M8 40 A28 28 0 0 1 64 40" fill="none" stroke="{RED}" stroke-width="7" stroke-linecap="round"/>'
        f'<path d="M8 40 A28 28 0 0 1 64 40" fill="none" stroke="{GREEN}" stroke-width="7" stroke-linecap="round" '
        f'stroke-dasharray="{frac * L:.2f} {L:.2f}"/></svg>'
    )


def kpi(label: str, value: str, sub: str = "", color: str | None = None, extra: str = "") -> str:
    return (
        f'<div class="kpi"><div><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value" style="color:{color or "#111827"}">{value}</div>'
        f'<div class="kpi-sub">{sub}</div></div><div>{extra}</div></div>'
    )


# ----------------------------------------------------------------------------
# Gráficos
# ----------------------------------------------------------------------------
def _crossings(x: np.ndarray, y: np.ndarray, base: float):
    """Inserta los puntos donde la curva cruza la línea base, para colorear verde/rojo prolijo."""
    xs, ys = [x[0]], [y[0]]
    for i in range(1, len(y)):
        a, b = y[i - 1] - base, y[i] - base
        if a * b < 0:
            t = a / (a - b)
            xs.append(x[i - 1] + t * (x[i] - x[i - 1]))
            ys.append(base)
        xs.append(x[i])
        ys.append(y[i])
    return np.array(xs, dtype=float), np.array(ys, dtype=float)


def equity_fig(curve: pd.DataFrame, base: float, por: str, con_drawdown: bool = True, height: int = 420):
    is_date = por == "dia"
    x = curve["x"]
    if is_date:
        epoch = pd.Timestamp("1970-01-01")
        xn = ((pd.to_datetime(x) - epoch) / pd.Timedelta(seconds=1)).to_numpy(dtype=float)
    else:
        xn = x.to_numpy(dtype=float)
    xs, ys = _crossings(xn, curve["equity"].to_numpy(dtype=float), base)
    xs_plot = (pd.Timestamp("1970-01-01") + pd.to_timedelta(xs, unit="s")) if is_date else xs

    rows = 2 if con_drawdown else 1
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.06,
                        row_heights=[0.72, 0.28] if con_drawdown else [1.0])
    for fill_y, col in [(np.maximum(ys, base), "rgba(22,163,74,0.22)"), (np.minimum(ys, base), "rgba(220,38,38,0.22)")]:
        fig.add_trace(go.Scatter(x=xs_plot, y=np.full(len(ys), base), line=dict(width=0),
                                 hoverinfo="skip", showlegend=False), row=1, col=1)
        fig.add_trace(go.Scatter(x=xs_plot, y=fill_y, fill="tonexty", fillcolor=col, line=dict(width=0),
                                 hoverinfo="skip", showlegend=False), row=1, col=1)
    fig.add_trace(go.Scatter(
        x=x, y=curve["equity"], mode="lines", line=dict(color=PURPLE, width=2.2), name="Equity",
        hovertemplate=("%{x|%d/%m/%Y}" if is_date else "Trade #%{x}") + "<br>Equity: $%{y:,.2f}<extra></extra>",
    ), row=1, col=1)
    fig.add_hline(y=base, line=dict(color=GRAY, width=1, dash="dot"), row=1, col=1)
    if con_drawdown:
        fig.add_trace(go.Scatter(
            x=x, y=curve["drawdown"], fill="tozeroy", mode="lines", line=dict(color=RED, width=1.2),
            fillcolor="rgba(220,38,38,0.18)", name="Drawdown",
            hovertemplate="Drawdown: $%{y:,.2f}<extra></extra>",
        ), row=2, col=1)
        fig.update_yaxes(title_text="Drawdown", row=2, col=1)
    fig.update_yaxes(tickprefix="$", separatethousands=True, gridcolor="#eef0f4")
    fig.update_xaxes(gridcolor="#f3f4f6", title_text=None if is_date else "N° de trade", row=rows, col=1)
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10), showlegend=False,
                      plot_bgcolor="white", paper_bgcolor="white", hovermode="x unified")
    return fig


def daily_bar_fig(daily: pd.DataFrame, height: int = 300):
    fig = go.Figure(go.Bar(
        x=daily["fecha"], y=daily["pnl_neto"],
        marker_color=[GREEN if v >= 0 else RED for v in daily["pnl_neto"]],
        customdata=daily["trades"],
        hovertemplate="%{x|%d/%m/%Y}<br>P&L: $%{y:,.2f}<br>Trades: %{customdata}<extra></extra>",
    ))
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white",
                      paper_bgcolor="white", bargap=0.25)
    fig.update_yaxes(tickprefix="$", gridcolor="#eef0f4", zerolinecolor="#cbd5e1")
    return fig


def score_fig(m: dict, height: int = 300):
    win_s = m["pct_ganadores"] * 100
    pf = m["profit_factor"]
    pf_s = 100 if np.isinf(pf) else min(pf / 2.5, 1) * 100
    r = m["ratio_media"]
    r_s = 100 if np.isinf(r) else min(r / 2.5, 1) * 100
    score = (win_s + pf_s + r_s) / 3
    cats = ["% ganadores", "Profit factor", "Gan./Pérd. media"]
    fig = go.Figure()
    fig.add_trace(go.Scatterpolar(r=[100, 100, 100, 100], theta=cats + [cats[0]], fill="toself",
                                  fillcolor="rgba(109,74,255,0.05)", line=dict(color="#d9d3ff"),
                                  hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatterpolar(r=[win_s, pf_s, r_s, win_s], theta=cats + [cats[0]], fill="toself",
                                  fillcolor="rgba(109,74,255,0.30)", line=dict(color=PURPLE, width=2),
                                  hovertemplate="%{theta}: %{r:.0f}/100<extra></extra>", showlegend=False))
    fig.update_layout(height=height, margin=dict(l=40, r=40, t=20, b=20), paper_bgcolor="white",
                      polar=dict(radialaxis=dict(visible=False, range=[0, 100]), bgcolor="white"))
    return fig, score


def group_figs(g: pd.DataFrame, key: str, titulo: str):
    h = max(260, 34 * len(g) + 80)
    f1 = go.Figure(go.Bar(y=g[key].astype(str), x=g["trades"], orientation="h", marker_color=PURPLE,
                          hovertemplate="%{y}: %{x} trades<extra></extra>"))
    f1.update_layout(title=f"Cantidad de trades por {titulo}", height=h, margin=dict(l=10, r=10, t=40, b=10),
                     plot_bgcolor="white", paper_bgcolor="white", yaxis=dict(autorange="reversed"))
    f2 = go.Figure(go.Bar(y=g[key].astype(str), x=g["pnl_neto"], orientation="h",
                          marker_color=[GREEN if v >= 0 else RED for v in g["pnl_neto"]],
                          hovertemplate="%{y}: $%{x:,.2f}<extra></extra>"))
    f2.update_layout(title=f"P&L neto por {titulo}", height=h, margin=dict(l=10, r=10, t=40, b=10),
                     plot_bgcolor="white", paper_bgcolor="white", yaxis=dict(autorange="reversed"),
                     xaxis=dict(tickprefix="$", zerolinecolor="#94a3b8"))
    return f1, f2


# ----------------------------------------------------------------------------
# Calendario
# ----------------------------------------------------------------------------
def shift_month(delta: int):
    y, m = st.session_state.cal_ym
    m += delta
    while m > 12:
        y, m = y + 1, m - 12
    while m < 1:
        y, m = y - 1, m + 12
    st.session_state.cal_ym = (y, m)


def go_today():
    t = date.today()
    st.session_state.cal_ym = (t.year, t.month)


def calendar_nav(key: str):
    y, m = st.session_state.cal_ym
    c1, c2, c3, c4 = st.columns([1, 1, 1, 6])
    c1.button("◀", key=f"{key}_prev", on_click=shift_month, args=(-1,), help="Mes anterior")
    c2.button("Hoy", key=f"{key}_today", on_click=go_today)
    c3.button("▶", key=f"{key}_next", on_click=shift_month, args=(1,), help="Mes siguiente")
    return y, m


def calendar_html(df: pd.DataFrame, year: int, month: int, compact: bool = False) -> str:
    daily = core.daily_summary(df)
    by_day = {d.date(): row for d, row in zip(daily["fecha"], daily.itertuples())} if len(daily) else {}
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)

    month_rows = daily[(daily["fecha"].dt.year == year) & (daily["fecha"].dt.month == month)] if len(daily) else daily
    m_pnl = month_rows["pnl_neto"].sum() if len(month_rows) else 0.0
    m_days = len(month_rows)
    m_trades = int(month_rows["trades"].sum()) if len(month_rows) else 0

    head = (
        f'<div class="cal-head"><div class="cal-title">{core.MESES_ES[month - 1]} {year}</div>'
        f'<div>Resultado del mes: <b style="color:{color_of(m_pnl)}">{money(m_pnl)}</b>'
        f' · {m_days} días operados · {m_trades} trades</div></div>'
    )
    dias = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
    html = [head, f'<table class="cal{" compact" if compact else ""}"><tr>']
    html += [f"<th>{d}</th>" for d in dias] + ["<th>Semana</th></tr>"]

    for n_w, week in enumerate(weeks, 1):
        html.append("<tr>")
        w_pnl, w_days, w_trades = 0.0, 0, 0
        for d in week:
            if d.month != month:
                html.append(f'<td class="out"><div class="dnum">{d.day}</div></td>')
                continue
            r = by_day.get(d)
            if r is None:
                html.append(f'<td><div class="dnum">{d.day}</div></td>')
                continue
            pnl, nt = r.pnl_neto, int(r.trades)
            w_pnl += pnl
            w_days += 1
            w_trades += nt
            cls = "win" if pnl > 0 else "loss" if pnl < 0 else "flat"
            wr = r.ganadores / nt * 100 if nt else 0
            meta = f"{nt} trade{'s' if nt != 1 else ''}"
            if not compact:
                meta += f"<br>{wr:.0f}% ganadores"
            html.append(
                f'<td class="{cls}"><div class="dnum">{d.day}</div>'
                f'<div class="pnl" style="color:{color_of(pnl)}">{short_money(pnl)}</div>'
                f'<div class="meta">{meta}</div></td>'
            )
        html.append(
            f'<td class="week"><div class="dnum">Semana {n_w}</div>'
            f'<div class="pnl" style="color:{color_of(w_pnl)}">{short_money(w_pnl) if w_days else "—"}</div>'
            f'<div class="meta">{w_days} días · {w_trades} trades</div></td></tr>'
        )
    html.append("</table>")
    return "".join(html)


# ----------------------------------------------------------------------------
# Configuración: base de datos y contraseña (desde st.secrets o variables de entorno)
# ----------------------------------------------------------------------------
def _secret(section: str, key: str, env: str) -> str | None:
    try:
        v = st.secrets.get(section, {}).get(key)
        if v:
            return str(v)
    except Exception:
        pass
    return os.environ.get(env)


core.configure(_secret("db", "url", "DATABASE_URL"))
APP_PASSWORD = _secret("auth", "password", "APP_PASSWORD")

if APP_PASSWORD and not st.session_state.get("auth_ok"):
    st.markdown("## 🔒 Diario de Trading")
    pw = st.text_input("Contraseña", type="password")
    if pw:
        if hmac.compare_digest(pw, APP_PASSWORD):
            st.session_state.auth_ok = True
            st.rerun()
        else:
            st.error("Contraseña incorrecta.")
    st.stop()

# ----------------------------------------------------------------------------
# Charts: imágenes guardadas en Supabase Storage (bucket privado)
# ----------------------------------------------------------------------------
def _supabase_url() -> str | None:
    url = _secret("supabase", "url", "SUPABASE_URL")
    if url:
        return url.rstrip("/")
    # Si no está, lo deduzco del usuario de la base: postgres.<proyecto>@...pooler.supabase.com
    mt = re.search(r"//postgres\.([a-z0-9]+)[:@]", _secret("db", "url", "DATABASE_URL") or "")
    return f"https://{mt.group(1)}.supabase.co" if mt else None


SB_URL = _supabase_url()
SB_KEY = _secret("supabase", "key", "SUPABASE_KEY")
SB_BUCKET = _secret("supabase", "bucket", "SUPABASE_BUCKET") or "charts"
CHARTS_OK = bool(SB_URL and SB_KEY)


def _sb_headers(extra: dict | None = None) -> dict:
    h = {"apikey": SB_KEY}
    if not SB_KEY.startswith("sb_"):  # claves viejas (JWT) también van en Authorization
        h["Authorization"] = f"Bearer {SB_KEY}"
    return {**h, **(extra or {})}


def comprimir_imagen(data: bytes) -> bytes:
    """Achica la captura (máx. 1920 px) y la pasa a WebP: de ~1-2 MB queda en ~100-300 KB."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    im = im.convert("RGB")
    im.thumbnail((1920, 1920))
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=82, method=4)
    return buf.getvalue()


def subir_chart(data: bytes, fecha: str) -> str:
    ruta = f"{fecha[:7]}/{uuid.uuid4().hex}.webp"
    r = requests.post(f"{SB_URL}/storage/v1/object/{SB_BUCKET}/{ruta}", data=comprimir_imagen(data),
                      headers=_sb_headers({"Content-Type": "image/webp", "x-upsert": "true"}), timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase respondió {r.status_code}: {r.text[:200]}")
    return ruta


@st.cache_data(ttl=3600, show_spinner=False, max_entries=300)
def bajar_chart(ruta: str) -> bytes:
    r = requests.get(f"{SB_URL}/storage/v1/object/{SB_BUCKET}/{ruta}", headers=_sb_headers(), timeout=30)
    r.raise_for_status()
    return r.content


def mostrar_chart(ruta) -> None:
    if not _txt(ruta):
        st.caption("Sin chart.")
        return
    if not CHARTS_OK:
        st.caption("Hay un chart guardado, pero falta configurar `[supabase]` en Secrets para verlo.")
        return
    try:
        st.image(bajar_chart(_txt(ruta)))
    except Exception as e:
        st.caption(f"No pude cargar el chart: {e}")


BITACORA_RUTA = "bitacora/entradas.json"
CATEGORIAS_BIT = ["💡 Enseñanza", "💭 Pensamiento", "⚠️ Error", "📏 Regla", "😤 Emoción", "🗺️ Plan", "📝 Otro"]
ANIMOS_BIT = ["", "😀 Muy bien", "🙂 Bien", "😐 Normal", "😕 Mal", "😣 Muy mal"]


def bitacora_cargar(forzar: bool = False) -> list[dict]:
    """Las notas de la bitácora se guardan como un archivo JSON en Supabase Storage."""
    if not forzar and "bitacora" in st.session_state:
        return st.session_state.bitacora
    r = requests.get(f"{SB_URL}/storage/v1/object/{SB_BUCKET}/{BITACORA_RUTA}", params={"t": int(time.time())},
                     headers=_sb_headers({"Cache-Control": "no-cache"}), timeout=20)
    if r.status_code == 404 or (r.status_code == 400 and "not found" in r.text.lower()):
        datos = []
    else:
        if r.status_code >= 300:
            raise RuntimeError(f"Supabase respondió {r.status_code}: {r.text[:200]}")
        datos = r.json()
    st.session_state.bitacora = datos
    return datos


def bitacora_guardar(entradas: list[dict]) -> None:
    r = requests.post(f"{SB_URL}/storage/v1/object/{SB_BUCKET}/{BITACORA_RUTA}",
                      data=json.dumps(entradas, ensure_ascii=False).encode("utf-8"),
                      headers=_sb_headers({"Content-Type": "application/json", "x-upsert": "true",
                                           "cache-control": "max-age=0"}), timeout=20)
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase respondió {r.status_code}: {r.text[:200]}")
    st.session_state.bitacora = entradas


AVISO_CHARTS = ("Para guardar charts falta configurar Supabase Storage en *Settings → Secrets* "
                "(sección `[supabase]`, clave `key`).")

MULT_OPC = 100.0  # cada contrato de opciones = 100 acciones
COMISION_CONTRATO = 0.65  # USD por contrato de opciones, se cobra al comprar y al vender
COMISION_FUTURO = 0.65  # USD por contrato de futuros, por lado (comprar y vender). Ajustalo a tu broker.

OPCIONES = ["Call", "Put"]
FUTUROS = ["Long", "Short"]
TIPOS = OPCIONES + FUTUROS

# Valor en USD de 1 punto de cada futuro (se reconoce por el comienzo del símbolo: MNQZ6, ES1!, etc.)
VALOR_PUNTO = {
    "MNQ": 2.0, "NQ": 20.0, "MES": 5.0, "ES": 50.0, "MYM": 0.5, "YM": 5.0,
    "M2K": 5.0, "RTY": 50.0, "MCL": 100.0, "CL": 1000.0, "MGC": 10.0, "GC": 100.0,
}


def valor_punto(simbolo) -> float | None:
    s = re.sub(r"[^A-Z0-9]", "", str(simbolo or "").upper())
    for raiz in sorted(VALOR_PUNTO, key=len, reverse=True):  # MNQ antes que NQ, MES antes que ES
        if s.startswith(raiz):
            return VALOR_PUNTO[raiz]
    return None


def parse_hora(v) -> tuple[str | None, bool]:
    """Acepta HH:MM o HH:MM:SS (también con punto). Devuelve ('HH:MM:SS', válida)."""
    t = str(v).strip() if v is not None and not (isinstance(v, float) and np.isnan(v)) else ""
    if not t:
        return None, True
    mt = re.fullmatch(r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?", t)
    if not mt:
        return None, False
    h, mi, se = int(mt.group(1)), int(mt.group(2)), int(mt.group(3) or 0)
    if h > 23 or mi > 59 or se > 59:
        return None, False
    return f"{h:02d}:{mi:02d}:{se:02d}", True


TAG_SALIDA = re.compile(r"^\s*\[Salida (\d{1,2}:\d{2}(?::\d{2})?)\]\s*")
TAG_FUT = re.compile(r"^\s*\[(Futuro|Long|Short)\]\s*", re.IGNORECASE)
TAG_CHART = re.compile(r"^\s*\[Chart ([^\]\s]+)\]\s*")


def _txt(v) -> str:
    """Texto limpio; None / NaN / NA -> ''."""
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return str(v).strip()


def separar_notas(notas) -> tuple[str | None, bool, str | None, str | None]:
    """La hora de salida, la marca de futuro y el chart se guardan al principio de las notas como
    "[Salida HH:MM:SS] [Futuro] [Chart ruta.webp] texto…" (así no hace falta cambiar la base de datos).
    Devuelve (hora_salida, es_futuro, chart, notas_sin_etiquetas)."""
    txt = _txt(notas)
    hs, fut, chart = None, False, None
    while True:
        mt = TAG_CHART.match(txt)
        if mt:
            chart = mt.group(1)
            txt = txt[mt.end():]
            continue
        mt = TAG_SALIDA.match(txt)
        if mt:
            hs = parse_hora(mt.group(1))[0]
            txt = txt[mt.end():]
            continue
        mt = TAG_FUT.match(txt)
        if mt:
            fut = fut or mt.group(1).lower() == "futuro"  # [Long]/[Short] de la versión anterior se descartan
            txt = txt[mt.end():]
            continue
        break
    return hs, fut, chart, txt.strip() or None


def unir_notas(hora_salida, tipo, notas, chart=None) -> str | None:
    partes = []
    hs = _txt(hora_salida)
    if hs:
        partes.append(f"[Salida {hs}]")
    if _txt(tipo) in FUTUROS:
        partes.append("[Futuro]")
    if _txt(chart):
        partes.append(f"[Chart {_txt(chart)}]")
    nt = _txt(notas)
    if nt:
        partes.append(nt)
    return " ".join(partes) or None


def _minutos(h) -> float:
    """'HH:MM' o 'HH:MM:SS' -> minutos (con decimales si hay segundos)."""
    try:
        partes = [int(x) for x in str(h).split(":")]
        hh, mm, ss = (partes + [0, 0])[:3]
        return hh * 60 + mm + ss / 60
    except Exception:
        return np.nan


def fmt_duracion(mins) -> str:
    if mins is None or pd.isna(mins) or mins < 0:
        return ""
    seg = int(round(mins * 60))
    h, resto = divmod(seg, 3600)
    m, s = divmod(resto, 60)
    if h:
        return f"{h} h {m:02d} min {s:02d} s"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def pnl_trade(tipo: str, simbolo, entrada: float, salida: float, cant: float, mult_guardado=None):
    """Devuelve (pnl_bruto, comisiones, multiplicador).
    Opciones (Call/Put): (salida - entrada) * 100 * contratos − 0,65 × 2 × contratos.
    Futuros Long:  (salida - entrada) * valor del punto * contratos − comisiones.
    Futuros Short: (entrada - salida) * valor del punto * contratos − comisiones."""
    if tipo in FUTUROS:
        mult = valor_punto(simbolo) or float(mult_guardado or 0) or 1.0
        signo = -1.0 if tipo == "Short" else 1.0
        return (salida - entrada) * mult * cant * signo, COMISION_FUTURO * 2 * cant, mult
    return (salida - entrada) * MULT_OPC * cant, COMISION_CONTRATO * 2 * cant, MULT_OPC


def aplicar_formula(d: pd.DataFrame) -> pd.DataFrame:
    if not len(d):
        return d
    d = d.copy()
    sep = d["notas"].map(separar_notas)
    d["hora_salida"] = sep.map(lambda x: x[0])
    es_fut = sep.map(lambda x: x[1]).astype(bool)
    d["chart"] = sep.map(lambda x: x[2])
    d["notas_txt"] = sep.map(lambda x: x[3])
    # Trades viejos sin la marca [Futuro]: Long/Short eran opciones (Call/Put)
    d.loc[~es_fut, "lado"] = d.loc[~es_fut, "lado"].replace({"Long": "Call", "Short": "Put"})
    d["instrumento"] = np.where(es_fut, "Futuros", "Opciones")
    d.loc[es_fut & ~d["lado"].isin(FUTUROS), "lado"] = "Long"

    ent = pd.to_numeric(d["entrada"], errors="coerce")
    sal = pd.to_numeric(d["salida"], errors="coerce")
    cant = pd.to_numeric(d["cantidad"], errors="coerce").fillna(1)
    mult_g = d["multiplicador"] if "multiplicador" in d.columns else pd.Series(None, index=d.index)
    res = [pnl_trade(l, s, e, x, c, mg)
           for l, s, e, x, c, mg in zip(d["lado"], d["simbolo"], ent, sal, cant, mult_g)]
    bruto = pd.Series([r[0] for r in res], index=d.index, dtype=float)
    for col in ("pnl_bruto", "pnl"):
        if col in d.columns:
            d[col] = bruto
    d["costo"] = [r[1] for r in res]
    if "multiplicador" in d.columns:
        d["multiplicador"] = [r[2] for r in res]
    d["pnl_neto"] = bruto - d["costo"]
    dur = d["hora_salida"].map(_minutos) - d["hora"].map(_minutos)
    d["duracion_min"] = dur.where(dur >= 0)
    d["duracion"] = dur.map(fmt_duracion)
    return d


try:
    df_all = aplicar_formula(core.load_trades())
except Exception as e:
    st.error(
        "No me pude conectar a la base de datos. Revisá la URL en *Settings → Secrets* "
        f"(sección `[db]`, clave `url`).\n\nDetalle: `{type(e).__name__}: {e}`"
    )
    st.stop()

# ----------------------------------------------------------------------------
# Filtros (sidebar)
# ----------------------------------------------------------------------------

with st.sidebar:
    st.markdown("## 📈 Diario de Trading")
    if core.is_remote():
        st.caption(f"☁️ Guardado permanente en {core.storage_label()}")
    else:
        st.warning("💾 Guardando en SQLite local. En Streamlit Cloud estos datos se borran al reiniciar: "
                   "configurá la base en *Settings → Secrets*.", icon="⚠️")
    capital = st.number_input("Capital inicial ($)", min_value=0.0, value=0.0, step=1000.0,
                              help="Opcional. Si lo cargás, la curva de equity arranca desde acá y se calculan % de retorno y drawdown %.")
    st.markdown("### Filtros")
    if len(df_all):
        dmin, dmax = df_all["dt"].min().date(), df_all["dt"].max().date()
        rango = st.date_input("Rango de fechas", value=(dmin, dmax), format="DD/MM/YYYY")
        simbolos = st.multiselect("Símbolos", sorted(df_all["simbolo"].unique()))
        instrumentos = st.multiselect("Instrumento", ["Opciones", "Futuros"])
        lados = st.multiselect("Tipo", TIPOS)
        setups_disp = sorted(df_all["setup"].dropna().astype(str).unique())
        setups = st.multiselect("Setup", setups_disp) if setups_disp else []
    else:
        rango, simbolos, instrumentos, lados, setups = (), [], [], [], []
        st.caption("Todavía no hay trades cargados.")

    st.divider()
    if st.button("🧪 Cargar datos de ejemplo"):
        core.add_many(core.demo_trades())
        st.rerun()
    with st.expander("🗑️ Borrar todos los trades"):
        ok = st.checkbox("Sí, quiero borrar todo")
        if st.button("Borrar todo", disabled=not ok, type="primary"):
            core.delete_all()
            st.rerun()

df = df_all
if len(df):
    if isinstance(rango, (tuple, list)) and len(rango) == 2:
        df = df[(df["dt"].dt.date >= rango[0]) & (df["dt"].dt.date <= rango[1])]
    elif isinstance(rango, (tuple, list)) and len(rango) == 1:
        df = df[df["dt"].dt.date >= rango[0]]
    if simbolos:
        df = df[df["simbolo"].isin(simbolos)]
    if instrumentos:
        df = df[df["instrumento"].isin(instrumentos)]
    if lados:
        df = df[df["lado"].isin(lados)]
    if setups:
        df = df[df["setup"].isin(setups)]
    df = df.reset_index(drop=True)

if "cal_ym" not in st.session_state:
    last = df_all["dt"].max() if len(df_all) else pd.Timestamp.today()
    st.session_state.cal_ym = (last.year, last.month)

m = core.compute_metrics(df, capital)
hay_datos = m["total_trades"] > 0

tabs = st.tabs(["📊 Dashboard", "➕ Cargar trades", "📋 Trades", "📓 Bitácora", "📅 Calendario",
                "📈 Curva de equity", "📑 Reportes", "⬇️ Exportar"])

# ----------------------------------------------------------------------------
# 1) DASHBOARD
# ----------------------------------------------------------------------------
with tabs[0]:
    hora = datetime.now().hour
    saludo = "Buen día" if hora < 13 else "Buenas tardes" if hora < 20 else "Buenas noches"
    st.markdown(f"#### {saludo} 👋")

    if not hay_datos:
        st.info("No hay trades para mostrar. Cargá tus órdenes en **➕ Cargar trades**, importá un CSV/Excel, "
                "o probá con **🧪 Cargar datos de ejemplo** en la barra lateral.")
    else:
        c = st.columns(5)
        c[0].markdown(kpi("P&L neto", money(m["pnl_neto"]),
                          f'{m["total_trades"]} trades · comisiones {money(m["costos"])}', color_of(m["pnl_neto"])),
                      unsafe_allow_html=True)
        c[1].markdown(kpi("Esperanza matemática", money(m["esperanza"]), "por trade",
                          color_of(m["esperanza"])), unsafe_allow_html=True)
        pf = m["profit_factor"]
        c[2].markdown(kpi("Profit factor", ratio(pf), "ganancia bruta / pérdida bruta",
                          extra=gauge_svg(1.0 if np.isinf(pf) else pf / (pf + 1))), unsafe_allow_html=True)
        c[3].markdown(kpi(
            "% trades ganadores", f'{m["pct_ganadores"] * 100:.1f}%',
            f'<span class="badge b-g">{m["ganadores"]}</span><span class="badge b-n">{m["break_even"]}</span>'
            f'<span class="badge b-r">{m["perdedores"]}</span>',
            extra=donut_svg(m["ganadores"], m["perdedores"])), unsafe_allow_html=True)
        aw, al = m["ganancia_media"], m["perdida_media"]
        frac = aw / (aw + al) * 100 if (aw + al) else 50
        bar = (f'<div class="ratio-bar"><div style="width:{frac:.0f}%;background:{GREEN}"></div>'
               f'<div style="width:{100 - frac:.0f}%;background:{RED}"></div></div>'
               f'<div class="kpi-sub"><span style="color:{GREEN}">{money(aw)}</span> &nbsp; '
               f'<span style="color:{RED}">-{money(al)}</span></div>')
        c[4].markdown(kpi("Gan. media / Pérd. media", ratio(m["ratio_media"]), bar), unsafe_allow_html=True)

        st.write("")
        c2 = st.columns(5)
        c2[0].markdown(kpi("Ratio ganadores vs perdedores", ratio(m["ratio_gan_perd"]),
                           f'{m["ganadores"]} ganadores / {m["perdedores"]} perdedores'), unsafe_allow_html=True)
        c2[1].markdown(kpi("Máximo drawdown", money(m["max_drawdown"]),
                           f'{m["max_drawdown_pct"] * 100:.2f}% del pico' if m["max_drawdown_pct"] is not None else "desde el pico de equity",
                           RED if m["max_drawdown"] < 0 else None), unsafe_allow_html=True)
        c2[2].markdown(kpi("Días verdes", f'{m["pct_dias_verdes"] * 100:.0f}%',
                           f'{m["dias_verdes"]} verdes · {m["dias_rojos"]} rojos · {m["dias_operados"]} operados',
                           extra=donut_svg(m["dias_verdes"], m["dias_rojos"])), unsafe_allow_html=True)
        c2[3].markdown(kpi("Mejor / peor trade", money(m["mejor_trade"]),
                           f'Peor: <span style="color:{RED}">{money(m["peor_trade"])}</span> · '
                           f'rachas {m["max_racha_ganadora"]}G / {m["max_racha_perdedora"]}P', GREEN),
                       unsafe_allow_html=True)
        dmin_all = df["duracion_min"].dropna() if "duracion_min" in df else pd.Series(dtype=float)
        if len(dmin_all):
            d_g = df.loc[df["pnl_neto"] > 0, "duracion_min"].dropna()
            d_p = df.loc[df["pnl_neto"] < 0, "duracion_min"].dropna()
            sub_t = (f'Ganadores: <span style="color:{GREEN}">{fmt_duracion(d_g.mean()) or "—"}</span> · '
                     f'Perdedores: <span style="color:{RED}">{fmt_duracion(d_p.mean()) or "—"}</span>'
                     f'<br>{len(dmin_all)} de {len(df)} trades con hora de salida')
            val_t = fmt_duracion(dmin_all.mean()) or "0 min"
        else:
            val_t, sub_t = "—", "Cargá la hora de entrada y de salida para calcularlo"
        c2[4].markdown(kpi("Tiempo promedio por trade", val_t, sub_t), unsafe_allow_html=True)

        with st.expander("¿Cómo se calcula la esperanza matemática?"):
            st.markdown(
                f"""
**Esperanza = %ganadores × ganancia media − %perdedores × pérdida media**

= {m['pct_ganadores'] * 100:.1f}% × {money(m['ganancia_media'])} − {m['pct_perdedores'] * 100:.1f}% × {money(m['perdida_media'])}
= **{money(m['esperanza'])} por trade**

Es lo que en promedio esperás ganar (o perder) cada vez que tomás un trade con este sistema.
Si es positiva, el sistema tiene ventaja. Los trades en break-even cuentan en el total pero no suman ni restan.
"""
            )

        st.write("")
        g1, g2, g3 = st.columns([1, 1.4, 1.4])
        with g1:
            st.markdown('<div class="panel-title">Score</div>', unsafe_allow_html=True)
            fig, score = score_fig(m, 280)
            st.plotly_chart(fig, key="dash_score")
            st.markdown(f"<div style='text-align:center'>Tu score: <b style='font-size:1.3rem'>{score:.1f}</b></div>",
                        unsafe_allow_html=True)
        with g2:
            st.markdown('<div class="panel-title">P&L neto acumulado diario</div>', unsafe_allow_html=True)
            st.plotly_chart(equity_fig(core.equity_curve(df, 0, "dia"), 0, "dia", False, 310), key="dash_eq")
        with g3:
            st.markdown('<div class="panel-title">P&L neto diario</div>', unsafe_allow_html=True)
            st.plotly_chart(daily_bar_fig(core.daily_summary(df), 310), key="dash_bar")

        st.write("")
        l, r = st.columns([1, 2.2])
        with l:
            st.markdown('<div class="panel-title">Últimos trades</div>', unsafe_allow_html=True)
            ult = df.sort_values(["dt", "hora", "id"], ascending=False).head(12)
            ult = ult[["fecha", "simbolo", "lado", "pnl_neto"]].rename(
                columns={"fecha": "Fecha", "simbolo": "Símbolo", "lado": "Tipo", "pnl_neto": "P&L neto"})
            st.dataframe(ult.style.map(color_pnl, subset=["P&L neto"]).format({"P&L neto": "${:,.2f}"}),
                         hide_index=True, height=440)
        with r:
            calendar_nav("dash")
            y, mo = st.session_state.cal_ym
            st.markdown(calendar_html(df, y, mo, compact=True), unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# 2) CARGAR TRADES
# ----------------------------------------------------------------------------
with tabs[1]:
    st.subheader("Cargar trades del día")

    ss = st.session_state
    st.caption("**Opciones (Call/Put):** P&L = (salida − entrada) × 100 × contratos − comisiones "
               "(USD 0,65 por contrato al comprar + USD 0,65 al vender). "
               "**Futuros:** Long = (salida − entrada) × valor del punto × contratos − comisiones; "
               "Short = (entrada − salida) × valor del punto × contratos − comisiones. "
               "Valor del punto: " + ", ".join(f"{k} ${v:g}" for k, v in VALOR_PUNTO.items()) + ".")
    st.markdown("""
<style>
.op-title {text-align:center; font-size:14px; color:rgb(49,51,63); line-height:1.6;}
.op-title.sep {border-left:1px solid #e5e7eb;}
.pos-title {font-weight:700; font-size:1.0rem; color:#1f1f1f; padding-top:6px;}
/* Centra cada grupo de botones debajo de su título */
[class*="st-key-f_opc_"], [class*="st-key-f_fut_"] {display:flex !important; justify-content:center !important;}
[data-testid='stColumn']:has(> div .op-title) [data-testid='stRadio'],
[data-testid='column']:has(> div .op-title) [data-testid='stRadio'] {width:fit-content !important; margin:0 auto !important;}
</style>""", unsafe_allow_html=True)

    # Cada posición del día es un bloque con sus propios campos (claves f_<campo>_<id>).
    # La fecha es una sola y vale para todas las posiciones.
    CAMPOS_POS = ("f_hora", "f_hora_sal", "f_sym", "f_opc", "f_fut", "f_ent", "f_sal", "f_qty",
                  "f_setup", "f_notas", "f_chart")

    def _nueva_pos(copiar_de: int | None = None) -> int:
        """Crea un bloque nuevo. Si se indica otro bloque, copia símbolo, tipo, contratos y setup."""
        pid = ss.pos_next
        ss.pos_next += 1
        if copiar_de is not None:
            for c in ("f_sym", "f_opc", "f_fut", "f_qty", "f_setup"):
                if f"{c}_{copiar_de}" in ss:
                    ss[f"{c}_{pid}"] = ss[f"{c}_{copiar_de}"]
        if not ss.get(f"f_opc_{pid}") and not ss.get(f"f_fut_{pid}"):
            ss[f"f_opc_{pid}"] = "Call"
        ss.setdefault(f"f_opc_{pid}", None)
        ss.setdefault(f"f_fut_{pid}", None)
        ss.setdefault(f"f_ent_{pid}", 0.0)
        ss.setdefault(f"f_sal_{pid}", 0.0)
        ss.setdefault(f"f_qty_{pid}", 1.0)
        return pid

    def _limpiar_pos(pid: int) -> None:
        for c in CAMPOS_POS:
            try:
                del ss[f"{c}_{pid}"]
            except Exception:
                pass

    def _agregar_pos():
        ss.pos_ids.append(_nueva_pos(copiar_de=ss.pos_ids[-1]))

    def _quitar_pos(pid: int):
        if pid in ss.pos_ids and len(ss.pos_ids) > 1:
            ss.pos_ids.remove(pid)
            _limpiar_pos(pid)

    # Opciones y Futuros son dos grupos, pero en cada posición solo puede quedar marcado uno
    # de los cuatro botones: al elegir en un grupo, el otro se desmarca.
    def _elige_opc(pid: int):
        if ss.get(f"f_opc_{pid}") is not None:
            ss[f"f_fut_{pid}"] = None

    def _elige_fut(pid: int):
        if ss.get(f"f_fut_{pid}") is not None:
            ss[f"f_opc_{pid}"] = None

    if "pos_ids" not in ss:
        ss.pos_next = 0
        ss.pos_ids = [_nueva_pos()]

    with st.container(border=True):
        fc, _ = st.columns([1.1, 4.8])
        f_fecha = fc.date_input("Fecha", value=date.today(), format="DD/MM/YYYY", key="f_fecha")
        st.caption("Agregá una posición por cada entrada que hiciste en el día (por ejemplo, 2 contratos a las "
                   "10:02 y otros 2 a las 10:03). Cada posición se guarda como un trade aparte con esta fecha.")

    posiciones = []
    varias = len(ss.pos_ids) > 1
    for n, pid in enumerate(ss.pos_ids, 1):
        with st.container(border=True):
            if varias:
                t1, t2 = st.columns([6, 1])
                t1.markdown(f'<div class="pos-title">Posición {n}</div>', unsafe_allow_html=True)
                t2.button("🗑️ Quitar", key=f"quitar_{pid}", on_click=_quitar_pos, args=(pid,),
                          help="Sacar esta posición del formulario")

            a2, a2b, a3, a4 = st.columns([1, 1, 1, 1.8])
            hora_txt = a2.text_input("Hora de entrada", key=f"f_hora_{pid}", placeholder="HH:MM:SS",
                                     help="Ej.: 11:02:35 (los segundos son opcionales)")
            hora_sal_txt = a2b.text_input("Hora de salida", key=f"f_hora_sal_{pid}", placeholder="HH:MM:SS",
                                          help="Ej.: 11:09:10 (los segundos son opcionales)")
            sym = a3.text_input("Símbolo", key=f"f_sym_{pid}", placeholder="QQQ, SPY, MNQ…")
            with a4:
                o1, o2 = st.columns(2, gap="small")
                with o1:
                    st.markdown('<div class="op-title">Opciones</div>', unsafe_allow_html=True)
                    st.radio("Opciones", OPCIONES, horizontal=True, key=f"f_opc_{pid}", on_change=_elige_opc,
                             args=(pid,), label_visibility="collapsed")
                with o2:
                    st.markdown('<div class="op-title sep">Futuros</div>', unsafe_allow_html=True)
                    st.radio("Futuros", FUTUROS, index=None, horizontal=True, key=f"f_fut_{pid}",
                             on_change=_elige_fut, args=(pid,), label_visibility="collapsed")
            lado = ss.get(f"f_opc_{pid}") or ss.get(f"f_fut_{pid}") or "Call"

            b1, b2, b3 = st.columns(3)
            ent = b1.number_input("Precio de entrada", min_value=0.0, step=0.25, format="%.4f", key=f"f_ent_{pid}")
            sal = b2.number_input("Precio de salida", min_value=0.0, step=0.25, format="%.4f", key=f"f_sal_{pid}")
            qty = b3.number_input("Cantidad de contratos", min_value=0.0, step=1.0, key=f"f_qty_{pid}")

            c1, c2 = st.columns([1, 2])
            setup = c1.text_input("Setup / estrategia (opcional)", key=f"f_setup_{pid}")
            notas = c2.text_input("Notas (opcional)", key=f"f_notas_{pid}")
            chart = st.file_uploader("📷 Chart de esta posición (opcional)", type=["png", "jpg", "jpeg", "webp"],
                                     disabled=not CHARTS_OK, key=f"f_chart_{pid}",
                                     help="Arrastrá la captura acá o tocá para elegirla. Se comprime sola antes de guardarse.")
            posiciones.append({"n": n, "hora_txt": hora_txt, "hora_sal_txt": hora_sal_txt, "sym": sym,
                               "lado": lado, "ent": ent, "sal": sal, "qty": qty, "setup": setup,
                               "notas": notas, "chart": chart})

    if not CHARTS_OK:
        st.caption(AVISO_CHARTS)
    bA, bB, _ = st.columns([1.3, 1.5, 4])
    bA.button("➕ Agregar posición", key="btn_agregar_pos", on_click=_agregar_pos,
              help="Suma otra entrada en el mismo día (copia símbolo, tipo, contratos y setup de la última)")
    enviado = bB.button("💾 Guardar trades" if varias else "💾 Guardar trade", type="primary", key="btn_guardar")

    if enviado:
        errores, listos = [], []
        for p in posiciones:
            pref = f"Posición {p['n']}: " if varias else ""
            h_ent, ok_h1 = parse_hora(p["hora_txt"])
            h_sal, ok_h2 = parse_hora(p["hora_sal_txt"])
            sym = p["sym"].strip().upper()
            if not (ok_h1 and ok_h2):
                errores.append(pref + "la hora tiene que tener el formato HH:MM:SS (por ejemplo 11:02:35) o HH:MM.")
            elif not sym:
                errores.append(pref + "falta el símbolo.")
            elif p["ent"] <= 0 or p["sal"] <= 0 or p["qty"] <= 0:
                errores.append(pref + "entrada, salida y cantidad tienen que ser mayores a 0.")
            elif p["lado"] in FUTUROS and valor_punto(sym) is None:
                errores.append(pref + f"no conozco el valor del punto de {sym}. Futuros reconocidos: "
                               f"{', '.join(VALOR_PUNTO)}. Para agregar otro, sumalo a VALOR_PUNTO en app.py.")
            else:
                listos.append({**p, "hora": h_ent, "hora_sal": h_sal, "sym": sym})

        if errores:
            for e in errores:
                st.error(e)
        else:
            fecha_txt = f_fecha.strftime("%Y-%m-%d")
            lineas, avisos, rutas, total, guardados = [], [], [], 0.0, 0
            try:
                for p in listos:
                    bruto, cost, mult = pnl_trade(p["lado"], p["sym"], p["ent"], p["sal"], p["qty"])
                    ruta_chart = None
                    if p["chart"] is not None:
                        try:
                            with st.spinner(f"Subiendo chart de la posición {p['n']}…"):
                                ruta_chart = subir_chart(p["chart"].getvalue(), fecha_txt)
                        except Exception as e:
                            avisos.append(f"Posición {p['n']}: el chart no se pudo subir ({e}).")
                    core.add_trade({
                        "fecha": fecha_txt,
                        "hora": p["hora"],
                        "simbolo": p["sym"], "lado": p["lado"],
                        "entrada": p["ent"], "salida": p["sal"], "cantidad": p["qty"],
                        "multiplicador": mult, "costo": cost,
                        "setup": p["setup"].strip() or None,
                        "notas": unir_notas(p["hora_sal"], p["lado"], p["notas"], ruta_chart),
                    })
                    guardados += 1
                    pnl = bruto - cost
                    total += pnl
                    dur_txt = ""
                    if p["hora"] and p["hora_sal"]:
                        dur_txt = fmt_duracion(_minutos(p["hora_sal"]) - _minutos(p["hora"]))
                        dur_txt = f" · duración {dur_txt}" if dur_txt else ""
                    hora_txt = f"{p['hora'][:5]} · " if p["hora"] else ""
                    lineas.append(f"{hora_txt}{p['sym']} {p['lado']} × {p['qty']:g} — P&L neto **{money(pnl)}** "
                                  f"(comisiones {money(cost)}){dur_txt}")
                    if ruta_chart:
                        rutas.append(ruta_chart)
            except Exception as e:
                st.error(f"Se guardaron {guardados} de {len(listos)} posiciones y después falló la base de datos: {e}. "
                         "Revisá la pestaña 📋 Trades antes de volver a guardar, para no duplicar.")
            else:
                # Formulario limpio: queda una sola posición con el símbolo, tipo, contratos y setup de la última.
                viejos = list(ss.pos_ids)
                nuevo = _nueva_pos(copiar_de=viejos[-1])
                for pid in viejos:
                    _limpiar_pos(pid)
                ss.pos_ids = [nuevo]
                if len(lineas) == 1:
                    ss.msg_ok = "Trade guardado: " + lineas[0]
                else:
                    ss.msg_ok = (f"Se guardaron **{len(lineas)} trades** del {f_fecha:%d/%m/%Y} — "
                                 f"P&L neto total **{money(total)}**\n\n" + "\n".join(f"- {x}" for x in lineas))
                ss.msg_chart = rutas
                if avisos:
                    ss.msg_err = (" ".join(avisos) + " Los trades se guardaron igual; podés agregar el chart "
                                  "después desde la pestaña 📋 Trades.")
                st.rerun()

    if ss.get("msg_ok"):
        st.success(ss.pop("msg_ok"))
        rutas_ok = ss.pop("msg_chart", None) or []
        for ruta in ([rutas_ok] if isinstance(rutas_ok, str) else rutas_ok):
            mostrar_chart(ruta)
    if ss.get("msg_err"):
        st.warning(ss.pop("msg_err"))

    st.divider()
    st.subheader("Importar desde CSV o Excel")
    st.caption("Columnas: **fecha, simbolo, entrada, salida, cantidad** (obligatorias) y opcionales "
               "**hora, lado (Call/Put), setup, notas**. Para futuros escribí **[Futuro]** al principio de las notas y lado Long/Short. Las comisiones se calculan solas. También acepta nombres en inglés "
               "(date, symbol, side, entry, exit, qty, fees…).")
    st.download_button("📄 Descargar plantilla CSV", core.template_csv(), "plantilla_trades.csv", "text/csv")
    up = st.file_uploader("Archivo", type=["csv", "xlsx", "xls"])
    if up is not None:
        try:
            raw = pd.read_csv(up, sep=None, engine="python") if up.name.lower().endswith(".csv") else pd.read_excel(up)
            prev = aplicar_formula(core.enrich(core.normalize_import(raw).assign(id=range(len(raw))))) if len(raw) else raw
            st.write(f"Se detectaron **{len(prev)}** trades válidos:")
            st.dataframe(prev.drop(columns=["id", "dt", "mes", "dia_semana"], errors="ignore").head(50), hide_index=True)
            if st.button("✅ Importar estos trades", type="primary"):
                n = core.add_many(raw)
                st.success(f"Se importaron {n} trades.")
                st.rerun()
        except Exception as e:
            st.error(f"No pude leer el archivo: {e}")

# ----------------------------------------------------------------------------
# 3) CALENDARIO
# ----------------------------------------------------------------------------
with tabs[4]:
    calendar_nav("cal")
    y, mo = st.session_state.cal_ym
    st.markdown(calendar_html(df, y, mo), unsafe_allow_html=True)

    mes_df = df[(df["dt"].dt.year == y) & (df["dt"].dt.month == mo)] if hay_datos else df
    if len(mes_df):
        st.write("")
        dias_op = sorted(mes_df["dt"].dt.date.unique(), reverse=True)
        dsel = st.selectbox("Ver detalle del día", dias_op, format_func=lambda d: f"{core.DIAS_ES[d.weekday()]} {d:%d/%m/%Y}")
        dd = mes_df[mes_df["dt"].dt.date == dsel].reset_index(drop=True)
        md = core.compute_metrics(dd)
        k = st.columns(4)
        k[0].markdown(kpi("P&L neto del día", money(md["pnl_neto"]), f'{md["total_trades"]} trades',
                          color_of(md["pnl_neto"])), unsafe_allow_html=True)
        k[1].markdown(kpi("% ganadores", f'{md["pct_ganadores"] * 100:.0f}%',
                          f'{md["ganadores"]}G / {md["perdedores"]}P'), unsafe_allow_html=True)
        k[2].markdown(kpi("Profit factor", ratio(md["profit_factor"])), unsafe_allow_html=True)
        k[3].markdown(kpi("Comisiones", money(md["costos"])), unsafe_allow_html=True)
        cc1, cc2 = st.columns([1.3, 1])
        with cc1:
            cols = ["hora", "hora_salida", "duracion", "simbolo", "instrumento", "lado", "entrada", "salida", "cantidad", "costo",
                    "pnl_neto", "setup", "notas_txt"]
            st.dataframe(dd[cols].style.map(color_pnl, subset=["pnl_neto"])
                         .format({"pnl_neto": "${:,.2f}", "costo": "${:,.2f}", "entrada": "{:,.2f}", "salida": "{:,.2f}"}),
                         hide_index=True,
                         column_config={"hora": "Entrada (hora)", "hora_salida": "Salida (hora)", "duracion": "Duración",
                                        "simbolo": "Símbolo", "lado": "Tipo", "instrumento": "Instrumento",
                                        "entrada": "Entrada",
                                        "salida": "Salida", "cantidad": "Contratos", "costo": "Comisiones",
                                        "pnl_neto": "P&L neto", "setup": "Setup", "notas_txt": "Notas"})
        with cc2:
            st.plotly_chart(equity_fig(core.equity_curve(dd, 0, "trade"), 0, "trade", False, 260), key="day_eq")

        st.markdown('<div class="panel-title">Trades del día con su chart</div>', unsafe_allow_html=True)
        for _, tr in dd.sort_values(["hora", "id"], na_position="last").iterrows():
            titulo = (f"{_txt(tr['hora']) or '--:--'} · {tr['simbolo']} {tr['lado']} · {money(tr['pnl_neto'], True)}"
                      + ("  📷" if _txt(tr["chart"]) else ""))
            with st.expander(titulo, expanded=bool(_txt(tr["chart"]))):
                if _txt(tr["setup"]) or _txt(tr["notas_txt"]):
                    st.caption(" · ".join(x for x in (_txt(tr["setup"]), _txt(tr["notas_txt"])) if x))
                mostrar_chart(tr["chart"])

# ----------------------------------------------------------------------------
# 4) CURVA DE EQUITY
# ----------------------------------------------------------------------------
with tabs[5]:
    if not hay_datos:
        st.info("Cargá trades para ver la curva de equity.")
    else:
        por = st.radio("Eje X", ["Por día", "Por trade"], horizontal=True)
        por_k = "dia" if por == "Por día" else "trade"
        curve = core.equity_curve(df, capital, por_k)
        k = st.columns(4)
        k[0].markdown(kpi("Capital final" if capital else "P&L acumulado", money(m["capital_final"]),
                          f'Retorno {m["retorno_pct"] * 100:.2f}%' if m["retorno_pct"] is not None else "",
                          color_of(m["pnl_neto"])), unsafe_allow_html=True)
        k[1].markdown(kpi("Máximo drawdown", money(m["max_drawdown"]),
                          f'{m["max_drawdown_pct"] * 100:.2f}%' if m["max_drawdown_pct"] is not None else "",
                          RED), unsafe_allow_html=True)
        k[2].markdown(kpi("Mejor día", money(m["mejor_dia"]), color=GREEN), unsafe_allow_html=True)
        k[3].markdown(kpi("Peor día", money(m["peor_dia"]), color=RED), unsafe_allow_html=True)
        st.plotly_chart(equity_fig(curve, capital, por_k, True, 560), key="eq_main")

        st.markdown('<div class="panel-title">Resultado mensual</div>', unsafe_allow_html=True)
        mm = core.monthly_summary(df)
        st.dataframe(
            mm.rename(columns={"mes": "Mes", "trades": "Trades", "ganadores": "Ganadores", "perdedores": "Perdedores",
                               "ganancia_bruta": "Ganancia bruta", "perdida_bruta": "Pérdida bruta",
                               "pnl_neto": "P&L neto", "pct_ganadores": "% ganadores", "esperanza": "Esperanza",
                               "pnl_acumulado": "Acumulado"})
            .style.map(color_pnl, subset=["P&L neto", "Esperanza", "Acumulado"])
            .format({"Ganancia bruta": "${:,.2f}", "Pérdida bruta": "${:,.2f}", "P&L neto": "${:,.2f}",
                     "% ganadores": "{:.1%}", "Esperanza": "${:,.2f}", "Acumulado": "${:,.2f}"}),
            hide_index=True,
        )

# ----------------------------------------------------------------------------
# 5) REPORTES
# ----------------------------------------------------------------------------
with tabs[6]:
    if not hay_datos:
        st.info("Cargá trades para ver los reportes.")
    else:
        opciones = {"Día de la semana": ("dia_semana", "día"), "Símbolo": ("simbolo", "símbolo"),
                    "Setup": ("setup", "setup"), "Hora": ("hora_bloque", "hora"), "Tipo (Call/Put/Long/Short)": ("lado", "tipo"),
                    "Instrumento (Opciones/Futuros)": ("instrumento", "instrumento"),
                    "Mes": ("mes", "mes")}
        sel = st.radio("Agrupar por", list(opciones), horizontal=True)
        key, titulo = opciones[sel]
        dfr = df.copy()
        dfr["setup"] = dfr["setup"].fillna("(sin setup)")
        dfr["hora_bloque"] = dfr["hora"].fillna("").astype(str).str[:2].map(lambda h: f"{h}:00" if h.strip() else "(sin hora)")
        g = core.group_summary(dfr, key)
        if key in ("hora_bloque", "mes"):
            g = g.sort_values(key).reset_index(drop=True)
        f1, f2 = group_figs(g, key, titulo)
        a, b = st.columns(2)
        a.plotly_chart(f1, key="rep_cnt")
        b.plotly_chart(f2, key="rep_pnl")
        st.dataframe(
            g.rename(columns={key: sel, "trades": "Trades", "ganadores": "Ganadores", "perdedores": "Perdedores",
                              "ganancia_bruta": "Ganancia bruta", "perdida_bruta": "Pérdida bruta",
                              "pnl_neto": "P&L neto", "pct_ganadores": "% ganadores", "esperanza": "Esperanza"})
            .style.map(color_pnl, subset=["P&L neto", "Esperanza"])
            .format({"Ganancia bruta": "${:,.2f}", "Pérdida bruta": "${:,.2f}", "P&L neto": "${:,.2f}",
                     "% ganadores": "{:.1%}", "Esperanza": "${:,.2f}"}),
            hide_index=True,
        )

        st.divider()
        st.markdown('<div class="panel-title">Ganadores vs perdedores</div>', unsafe_allow_html=True)
        w, l = df[df["pnl_neto"] > 0], df[df["pnl_neto"] < 0]
        comp = pd.DataFrame({
            "Métrica": ["Cantidad", "P&L total", "P&L medio", "Mayor", "Cantidad media de contratos", "Comisión media"],
            "Ganadores": [len(w), money(w["pnl_neto"].sum()), money(w["pnl_neto"].mean() if len(w) else 0),
                          money(w["pnl_neto"].max() if len(w) else 0), f'{w["cantidad"].mean() if len(w) else 0:.2f}',
                          money(w["costo"].mean() if len(w) else 0)],
            "Perdedores": [len(l), money(l["pnl_neto"].sum()), money(l["pnl_neto"].mean() if len(l) else 0),
                           money(l["pnl_neto"].min() if len(l) else 0), f'{l["cantidad"].mean() if len(l) else 0:.2f}',
                           money(l["costo"].mean() if len(l) else 0)],
        })
        c1, c2 = st.columns([1, 1.3])
        c1.dataframe(comp.astype(str), hide_index=True)
        hist = go.Figure(go.Histogram(x=df["pnl_neto"], nbinsx=30, marker_color=PURPLE,
                                      hovertemplate="P&L: %{x}<br>Trades: %{y}<extra></extra>"))
        hist.add_vline(x=0, line=dict(color=GRAY, dash="dot"))
        hist.update_layout(title="Distribución de P&L por trade", height=300, margin=dict(l=10, r=10, t=40, b=10),
                           plot_bgcolor="white", paper_bgcolor="white", xaxis=dict(tickprefix="$"))
        c2.plotly_chart(hist, key="rep_hist")

# ----------------------------------------------------------------------------
# 6) TRADES (editar / borrar)
# ----------------------------------------------------------------------------
with tabs[2]:
    if not hay_datos:
        st.info("No hay trades (o los filtros no dejan ninguno).")
    else:
        st.caption("Editá cualquier celda, agregá filas abajo o seleccioná filas y borralas con la papelera. "
                   "Después tocá **Guardar cambios**. El P&L se recalcula al guardar.")
        edit = df[core.COLUMNS + ["pnl_neto"]].copy()
        edit["fecha"] = pd.to_datetime(edit["fecha"]).dt.date
        # La hora de salida va en su propia columna (por dentro se guarda en las notas)
        edit["notas"] = df["notas_txt"].values
        edit.insert(list(edit.columns).index("hora") + 1, "hora_salida", df["hora_salida"].values)
        edited = st.data_editor(
            edit, num_rows="dynamic", hide_index=True, key="editor",
            column_config={
                "id": st.column_config.NumberColumn("ID", disabled=True),
                "fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", required=True),
                "hora": st.column_config.TextColumn("Hora entrada", help="HH:MM:SS"),
                "hora_salida": st.column_config.TextColumn("Hora salida", help="HH:MM:SS"),
                "simbolo": st.column_config.TextColumn("Símbolo", required=True),
                "lado": st.column_config.SelectboxColumn("Tipo", options=TIPOS, default="Call", required=True,
                                                         help="Call/Put = opciones · Long/Short = futuros"),
                "entrada": st.column_config.NumberColumn("Entrada", format="%.2f", required=True),
                "salida": st.column_config.NumberColumn("Salida", format="%.2f", required=True),
                "cantidad": st.column_config.NumberColumn("Contratos", required=True),
                "multiplicador": None,  # 100 en opciones; en futuros, el valor del punto
                "costo": st.column_config.NumberColumn("Comisiones", format="$%.2f", disabled=True),
                "setup": st.column_config.TextColumn("Setup"),
                "notas": st.column_config.TextColumn("Notas", width="large"),
                "pnl_neto": st.column_config.NumberColumn("P&L neto", format="$%.2f", disabled=True),
            },
        )
        if st.button("💾 Guardar cambios", type="primary"):
            try:
                guardar = edited.copy()
                for col in ("hora", "hora_salida"):
                    res_h = [parse_hora(v) for v in guardar[col]]
                    if not all(ok for _, ok in res_h):
                        raise ValueError(f"hay una {'hora de entrada' if col == 'hora' else 'hora de salida'} "
                                         "mal escrita; usá HH:MM:SS (ej. 11:02:35)")
                    guardar[col] = [h for h, _ in res_h]
                malos = [str(sy) for sy, ld in zip(guardar["simbolo"], guardar["lado"])
                         if ld in FUTUROS and valor_punto(sy) is None]
                if malos:
                    raise ValueError(f"no conozco el valor del punto de {', '.join(sorted(set(malos)))} "
                                     f"(futuros reconocidos: {', '.join(VALOR_PUNTO)})")
                chart_de = dict(zip(df["id"], df["chart"]))
                guardar["notas"] = [unir_notas(hs, ld, nt, chart_de.get(i)) for i, hs, ld, nt in
                                    zip(guardar["id"], guardar["hora_salida"], guardar["lado"], guardar["notas"])]
                num = {c: pd.to_numeric(guardar[c], errors="coerce").fillna(0) for c in ("entrada", "salida", "cantidad")}
                calc = [pnl_trade(ld, sy, e, x, c)
                        for ld, sy, e, x, c in zip(guardar["lado"], guardar["simbolo"], num["entrada"],
                                                   num["salida"], num["cantidad"])]
                guardar["costo"] = [r[1] for r in calc]
                guardar["multiplicador"] = [r[2] for r in calc]
                guardar = guardar.drop(columns=["pnl_neto", "hora_salida"])
                n_upd, n_new, n_del = core.save_edits(df["id"].tolist(), guardar)
                st.success(f"Listo: {n_upd} actualizados, {n_new} nuevos, {n_del} borrados.")
                st.rerun()
            except Exception as e:
                st.error(f"No se pudo guardar: {e}")

        st.divider()
        st.subheader("📷 Chart de un trade")
        orden = df.sort_values(["dt", "hora", "id"], ascending=False)
        etiquetas = {int(r.id): (f"{r.dt:%d/%m/%Y} {_txt(r.hora)} · {r.simbolo} {r.lado} · "
                                 f"{money(r.pnl_neto, True)}{'  📷' if _txt(r.chart) else ''}")
                     for r in orden.itertuples()}
        tid = st.selectbox("Elegí el trade", list(etiquetas), format_func=etiquetas.get, key="chart_tid")
        tr = df[df["id"] == tid].iloc[0]
        v1, v2 = st.columns([2, 1])
        with v1:
            mostrar_chart(tr["chart"])
        with v2:
            if not CHARTS_OK:
                st.info(AVISO_CHARTS)
            else:
                with st.form("form_chart", clear_on_submit=True):
                    nuevo = st.file_uploader("Reemplazar chart" if _txt(tr["chart"]) else "Agregar chart",
                                             type=["png", "jpg", "jpeg", "webp"])
                    quitar = st.checkbox("Quitar el chart de este trade") if _txt(tr["chart"]) else False
                    ok_chart = st.form_submit_button("💾 Guardar chart", type="primary")
                if ok_chart and (nuevo is not None or quitar):
                    try:
                        ruta = None
                        if nuevo is not None:
                            with st.spinner("Subiendo chart…"):
                                ruta = subir_chart(nuevo.getvalue(), pd.Timestamp(tr["dt"]).strftime("%Y-%m-%d"))
                        fila = df.loc[df["id"] == tid, core.COLUMNS].copy()
                        fila["fecha"] = pd.to_datetime(fila["fecha"]).dt.date
                        fila["notas"] = unir_notas(tr["hora_salida"], tr["lado"], tr["notas_txt"], ruta)
                        core.save_edits([tid], fila)
                        st.rerun()
                    except Exception as e:
                        st.error(f"No se pudo guardar el chart: {e}")

# ----------------------------------------------------------------------------
# BITÁCORA (enseñanzas, pensamientos, errores, reglas…)
# ----------------------------------------------------------------------------
with tabs[3]:
    st.subheader("📓 Bitácora")
    st.caption("Registrá enseñanzas, pensamientos, errores, reglas y emociones. Se guarda en tu Supabase.")
    if not CHARTS_OK:
        st.info("Para usar la bitácora falta configurar Supabase en *Settings → Secrets* (sección `[supabase]`, clave `key`).")
    else:
        try:
            notas_bit = bitacora_cargar()
        except Exception as e:
            notas_bit = None
            st.error(f"No pude leer la bitácora: {e}")

        if notas_bit is not None:
            with st.form("nueva_nota", clear_on_submit=True):
                n1, n2, n3 = st.columns([1, 1.3, 1.3])
                nb_fecha = n1.date_input("Fecha", value=date.today(), format="DD/MM/YYYY")
                nb_cat = n2.selectbox("Categoría", CATEGORIAS_BIT)
                nb_animo = n3.selectbox("¿Cómo te sentías?", ANIMOS_BIT, format_func=lambda x: x or "—")
                nb_titulo = st.text_input("Título", placeholder="Ej.: No operar después de 2 pérdidas seguidas")
                nb_texto = st.text_area("Qué aprendiste, qué pensaste, qué vas a hacer distinto…", height=160)
                nb_ok = st.form_submit_button("💾 Guardar en la bitácora", type="primary")
            if nb_ok:
                if not (nb_titulo.strip() or nb_texto.strip()):
                    st.error("Escribí al menos un título o un texto.")
                else:
                    try:
                        notas_bit = notas_bit + [{
                            "id": uuid.uuid4().hex, "fecha": nb_fecha.isoformat(),
                            "creado": datetime.now().isoformat(timespec="seconds"),
                            "categoria": nb_cat, "animo": nb_animo,
                            "titulo": nb_titulo.strip(), "texto": nb_texto.strip(),
                        }]
                        bitacora_guardar(notas_bit)
                        st.session_state.msg_bit = "Nota guardada en la bitácora."
                        st.rerun()
                    except Exception as e:
                        st.error(f"No se pudo guardar: {e}")
            if st.session_state.get("msg_bit"):
                st.success(st.session_state.pop("msg_bit"))

            st.divider()
            if not notas_bit:
                st.info("Todavía no hay notas. Escribí la primera arriba.")
            else:
                f1, f2, f3 = st.columns([1.4, 1.4, 1])
                fb_cats = f1.multiselect("Filtrar por categoría", CATEGORIAS_BIT)
                fb_txt = f2.text_input("Buscar", placeholder="Palabra o frase…")
                fb_orden = f3.radio("Orden", ["Más nuevas", "Más viejas"], horizontal=True)
                lista = [n for n in notas_bit
                         if (not fb_cats or n.get("categoria") in fb_cats)
                         and (not fb_txt.strip() or fb_txt.strip().lower() in
                              f"{n.get('titulo', '')} {n.get('texto', '')}".lower())]
                lista.sort(key=lambda n: (n.get("fecha", ""), n.get("creado", "")),
                           reverse=fb_orden == "Más nuevas")
                st.caption(f"{len(lista)} de {len(notas_bit)} notas")

                for n in lista:
                    try:
                        f_txt = date.fromisoformat(n.get("fecha", "")).strftime("%d/%m/%Y")
                    except ValueError:
                        f_txt = n.get("fecha", "")
                    resumen = n.get("titulo") or (n.get("texto", "")[:70] + ("…" if len(n.get("texto", "")) > 70 else ""))
                    cab = f"{f_txt} · {n.get('categoria', '')} · {resumen}" + (f" · {n['animo']}" if n.get("animo") else "")
                    with st.expander(cab):
                        if n.get("texto"):
                            st.markdown(n["texto"])
                        with st.popover("✏️ Editar o borrar"):
                            with st.form(f"edit_bit_{n['id']}"):
                                e1, e2, e3 = st.columns(3)
                                try:
                                    fecha_ini = date.fromisoformat(n.get("fecha", ""))
                                except ValueError:
                                    fecha_ini = date.today()
                                ed_fecha = e1.date_input("Fecha", value=fecha_ini, format="DD/MM/YYYY")
                                cat_ini = n.get("categoria") if n.get("categoria") in CATEGORIAS_BIT else CATEGORIAS_BIT[-1]
                                ed_cat = e2.selectbox("Categoría", CATEGORIAS_BIT, index=CATEGORIAS_BIT.index(cat_ini))
                                an_ini = n.get("animo") if n.get("animo") in ANIMOS_BIT else ""
                                ed_animo = e3.selectbox("Ánimo", ANIMOS_BIT, index=ANIMOS_BIT.index(an_ini),
                                                        format_func=lambda x: x or "—")
                                ed_titulo = st.text_input("Título", value=n.get("titulo", ""))
                                ed_texto = st.text_area("Texto", value=n.get("texto", ""), height=160)
                                ed_borrar = st.checkbox("Quiero borrar esta nota")
                                b1, b2 = st.columns(2)
                                ed_ok = b1.form_submit_button("💾 Guardar cambios", type="primary")
                                ed_del = b2.form_submit_button("🗑️ Borrar")
                            if ed_del and not ed_borrar:
                                st.warning("Marcá «Quiero borrar esta nota» para confirmar.")
                            elif ed_ok or ed_del:
                                try:
                                    if ed_del:
                                        nuevas = [x for x in notas_bit if x.get("id") != n["id"]]
                                    else:
                                        nuevas = [({**x, "fecha": ed_fecha.isoformat(), "categoria": ed_cat,
                                                    "animo": ed_animo, "titulo": ed_titulo.strip(),
                                                    "texto": ed_texto.strip()} if x.get("id") == n["id"] else x)
                                                  for x in notas_bit]
                                    bitacora_guardar(nuevas)
                                    st.session_state.msg_bit = "Nota borrada." if ed_del else "Cambios guardados."
                                    st.rerun()
                                except Exception as e:
                                    st.error(f"No se pudo guardar: {e}")

                csv_bit = pd.DataFrame(lista)[["fecha", "categoria", "animo", "titulo", "texto"]].to_csv(index=False).encode("utf-8")
                st.download_button("📄 Descargar bitácora (CSV)", csv_bit, f"bitacora_{date.today():%Y%m%d}.csv", "text/csv")

# ----------------------------------------------------------------------------
# 7) EXPORTAR
# ----------------------------------------------------------------------------
with tabs[7]:
    st.subheader("Exportar resultados")
    if not hay_datos:
        st.info("No hay datos para exportar.")
    else:
        st.markdown(
            f"Se exportan los **{len(df)} trades** que pasan los filtros actuales, en un Excel con las hojas: "
            "**Resumen** (todas las métricas), **Trades**, **Diario** (con gráfico de equity y P&L diario), "
            "**Mensual**, **Por símbolo**, **Por día de semana** y **Por setup**."
        )
        nombre = f"diario_trading_{date.today():%Y%m%d}"
        c1, c2 = st.columns(2)
        c1.download_button("📥 Descargar Excel", core.build_excel(df, capital), f"{nombre}.xlsx",
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
        csv = df.drop(columns=["dt", "notas_txt"], errors="ignore").to_csv(index=False).encode("utf-8")
        c2.download_button("📄 Descargar CSV de trades", csv, f"{nombre}.csv", "text/csv")
