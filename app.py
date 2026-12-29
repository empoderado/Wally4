from __future__ import annotations

import streamlit as st

from modules import asesores, gerencia_asesores, auditoria, config_wally, crm, cumplimiento_coleccion, dashboard_wally, diagnostico_tienda, embarques, existencias, gerencia, maria_agent, presupuesto, reportes, rotacion_analisis, traffic, training, traslados

from services.env import env_value
from services.local_store import init_store
from services.paths import APP_DIR


APP_ICON = APP_DIR / "assets" / "WallyAgent_icon.png"
if not APP_ICON.exists():
    APP_ICON = APP_DIR / "assets" / "Wallyicono.png"

APP_NAME = env_value("APP_NAME", "WallyAgent")

st.set_page_config(
    page_title=APP_NAME,
    page_icon=str(APP_ICON),
    layout="wide",
    initial_sidebar_state="collapsed",
)


CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&display=swap');
html, body, .stApp {
    -webkit-translate: no !important;
    translate: no !important;
}
* {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif !important;
}
:root {
    --wally-charcoal: #0e0c15;
    --wally-charcoal-2: #181222;
    --wally-red: #6c1c36;
    --wally-blue: #3b82f6;
    --wally-teal: #0f766e;
    --wally-amber: #d97706;
    --wally-ink: #0f172a;
    --wally-muted: #64748b;
    --wally-bg: #fcfbfa;
    --wally-surface: #ffffff;
    --wally-surface-2: #f8fafc;
    --wally-border: #e2e8f0;
    --wally-shadow: 0 6px 20px rgba(108, 28, 54, 0.04), 0 2px 8px rgba(0, 0, 0, 0.02);
}
.stApp {
    background:
        linear-gradient(180deg, #ffffff 0, var(--wally-bg) 245px),
        var(--wally-bg);
    color: var(--wally-ink);
}
#MainMenu, footer, header, [data-testid="stToolbar"], [data-testid="stDecoration"] {
    visibility: hidden;
    height: 0;
}
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, var(--wally-charcoal) 0%, var(--wally-charcoal-2) 100%);
    border-right: 1px solid rgba(255,255,255,.08);
    min-width: 300px !important;
    max-width: 320px !important;
}
[data-testid="stSidebarContent"],
[data-testid="stSidebar"] > div:first-child {
    height: 100vh;
    overflow-y: scroll !important;
    overflow-x: hidden;
    scrollbar-gutter: stable;
    scrollbar-width: auto;
    scrollbar-color: rgba(255,255,255,.55) rgba(255,255,255,.10);
}
[data-testid="stSidebarContent"]::-webkit-scrollbar,
[data-testid="stSidebar"] > div:first-child::-webkit-scrollbar {
    width: 12px;
}
[data-testid="stSidebarContent"]::-webkit-scrollbar-track,
[data-testid="stSidebar"] > div:first-child::-webkit-scrollbar-track {
    background: rgba(255,255,255,.10);
}
[data-testid="stSidebarContent"]::-webkit-scrollbar-thumb,
[data-testid="stSidebar"] > div:first-child::-webkit-scrollbar-thumb {
    background: rgba(255,255,255,.55);
    border: 3px solid transparent;
    border-radius: 999px;
    background-clip: padding-box;
}
[data-testid="stSidebarContent"]::-webkit-scrollbar-thumb:hover,
[data-testid="stSidebar"] > div:first-child::-webkit-scrollbar-thumb:hover {
    background: rgba(255,255,255,.75);
    border: 3px solid transparent;
    background-clip: padding-box;
}
[data-testid="stSidebar"][aria-expanded="false"] {
    min-width: 0 !important;
    max-width: 0 !important;
    width: 0 !important;
}
[data-testid="stSidebarCollapsedControl"] {
    left: .75rem;
    top: .75rem;
    background: #ffffff;
    border: 1px solid var(--wally-border);
    border-radius: 8px;
    box-shadow: var(--wally-shadow);
}
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] p,
[data-testid="stSidebar"] span,
[data-testid="stSidebar"] h1,
[data-testid="stSidebar"] h2,
[data-testid="stSidebar"] h3 {
    color: #f8fafc !important;
    font-size: .86rem !important;
}
[data-testid="stSidebar"] input,
[data-testid="stSidebar"] textarea,
[data-testid="stSidebar"] [data-baseweb="select"] * {
    color: #0f172a !important;
    font-size: .86rem !important;
}
[data-testid="stSidebar"] [role="radiogroup"] {
    gap: 4px;
}
[data-testid="stSidebar"] [role="radiogroup"] label {
    background: rgba(255,255,255,.045);
    border: 1px solid rgba(255,255,255,.07);
    border-radius: 8px;
    padding: 6px 10px;
    min-height: 34px;
    transition: background 0.2s ease, border-color 0.2s ease;
}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {
    background: rgba(255,255,255,.09);
    border-color: rgba(255,255,255,.15);
}
.block-container {
    max-width: 100%;
    padding: 1.05rem 1rem 2rem 1rem;
}
h1 {
    color: var(--wally-ink);
    font-size: 2.05rem;
    line-height: 1.05;
    margin: 0 0 .18rem 0;
    font-weight: 780;
    letter-spacing: 0;
}
.wally-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 12px;
}
.wally-brand-mark {
    width: 34px;
    height: 34px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    background: #ffffff;
    color: var(--wally-red);
    font-weight: 900;
    box-shadow: 0 7px 22px rgba(108, 28, 54, .35);
}
.wally-brand-title {
    color: #ffffff;
    font-size: 1.05rem;
    font-weight: 780;
    line-height: 1.05;
}
.wally-brand-subtitle {
    color: #cbd5e1;
    font-size: .75rem;
    margin-top: 2px;
}
.wally-sidebar-status {
    background: rgba(255,255,255,.08);
    border: 1px solid rgba(255,255,255,.12);
    border-radius: 8px;
    padding: 9px 10px;
    margin: 10px 0 12px 0;
}
.wally-sidebar-status div {
    display: flex;
    justify-content: space-between;
    gap: 8px;
    color: #dbeafe;
    font-size: .75rem;
    line-height: 1.5;
}
.wally-page-heading {
    margin: .1rem 0 1rem 0;
}
.wally-eyebrow {
    color: var(--wally-red);
    font-size: .72rem;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: .08em;
    margin-bottom: 4px;
}
.wally-subtitle {
    color: var(--wally-muted);
    font-size: .98rem;
    margin-bottom: .1rem;
}
.wally-badge-live {
    background: linear-gradient(135deg, #059669 0%, #10b981 100%);
    color: #ffffff;
    font-size: 0.68rem;
    font-weight: 750;
    padding: 3px 9px;
    border-radius: 999px;
    margin-left: 8px;
    letter-spacing: 0.02em;
    box-shadow: 0 2px 8px rgba(16, 185, 129, 0.25);
}
.wally-badge-warn {
    background: linear-gradient(135deg, #d97706 0%, #f59e0b 100%);
    color: #ffffff;
    font-size: 0.68rem;
    font-weight: 750;
    padding: 3px 9px;
    border-radius: 999px;
    margin-left: 8px;
    letter-spacing: 0.02em;
    box-shadow: 0 2px 8px rgba(217, 119, 6, 0.25);
}
.wally-filter-bar,
.wally-kpi-band-header {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 0.84rem;
    color: #334155;
    margin: 2px 0 8px 0;
}
.wally-kpi-band-header {
    margin: 10px 0 6px 0;
}
.wally-kpi-pill {
    display: inline-flex;
    align-items: center;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    background: #eff6ff;
    color: #1d4ed8;
    border: 1px solid #bfdbfe;
}
.wally-kpi-pill-mtd {
    background: #fdf2f8;
    color: #6c1c36;
    border: 1px solid #fbcfe8;
}
.wally-card {
    position: relative;
    background: rgba(255, 255, 255, 0.85);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid rgba(226, 232, 240, 0.8);
    border-radius: 14px;
    padding: 14px 15px 12px 15px;
    box-shadow: 0 4px 16px rgba(15, 23, 42, 0.04), 0 1px 3px rgba(0, 0, 0, 0.02);
    min-height: 116px;
    height: 116px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    text-align: center;
    transition: transform 0.25s cubic-bezier(0.4, 0, 0.2, 1), box-shadow 0.25s cubic-bezier(0.4, 0, 0.2, 1);
}
.wally-card:hover {
    transform: translateY(-4px);
    box-shadow: 0 12px 28px rgba(15, 23, 42, 0.08), 0 4px 12px rgba(0, 0, 0, 0.03);
    border-color: rgba(59, 130, 246, 0.3);
}
.wally-card::before {
    content: "";
    position: absolute;
    left: 14px;
    right: 14px;
    top: 0;
    width: auto;
    height: 4px;
    background: var(--wally-blue);
    border-radius: 0 0 6px 6px;
}
.wally-card-good {
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.95) 0%, rgba(240, 253, 244, 0.7) 100%);
}
.wally-card-good::before { background: linear-gradient(90deg, #059669, #10b981); }

.wally-card-bad {
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.95) 0%, rgba(255, 241, 242, 0.7) 100%);
}
.wally-card-bad::before { background: linear-gradient(90deg, #be123c, #e11d48); }

.wally-card-neutral {
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.95) 0%, rgba(239, 246, 255, 0.7) 100%);
}
.wally-card-neutral::before { background: linear-gradient(90deg, #1d4ed8, #3b82f6); }

.wally-card-mtd {
    background: linear-gradient(180deg, #ffffff 0%, #fdf2f8 100%) !important;
    border-color: rgba(108, 28, 54, 0.22) !important;
}
.wally-card-mtd::before { background: linear-gradient(90deg, #6c1c36, #9d174d) !important; }

.wally-card-header {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
}
.wally-card-icon {
    font-size: 0.9rem;
}
.wally-label {
    color: var(--wally-muted);
    font-size: .68rem;
    font-weight: 850;
    text-transform: uppercase;
    letter-spacing: .04em;
    line-height: 1.12;
    min-height: 26px;
    margin-bottom: .2rem;
    overflow-wrap: anywhere;
    text-align: center;
}
.wally-value {
    color: var(--wally-ink);
    font-size: clamp(1.0rem, 1.32vw, 1.38rem);
    font-weight: 800;
    font-variant-numeric: tabular-nums;
    line-height: 1.08;
    overflow-wrap: anywhere;
    letter-spacing: -0.015em;
    min-height: 31px;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
}
.wally-delta {
    font-size: .74rem;
    font-weight: 750;
    font-variant-numeric: tabular-nums;
    margin-top: .2rem;
    min-height: 18px;
    line-height: 1.15;
    text-align: center;
}
.wally-good { color: #047857; }
.wally-bad { color: #be123c; }
.wally-muted { color: var(--wally-muted); }
.wally-section-title {
    font-size: 1.05rem;
    font-weight: 800;
    color: var(--wally-ink);
    margin: 1.1rem 0 .6rem 0;
    display: flex;
    align-items: center;
    gap: 9px;
}
.wally-section-title::before {
    content: "";
    width: 6px;
    height: 20px;
    border-radius: 4px;
    background: linear-gradient(180deg, var(--wally-red) 0%, var(--wally-blue) 100%);
}
.wally-panel, .wally-page-shell {
    background: rgba(255, 255, 255, 0.9);
    backdrop-filter: blur(10px);
    border: 1px solid var(--wally-border);
    border-radius: 14px;
    padding: 14px 16px 10px 16px;
    box-shadow: var(--wally-shadow);
    margin-bottom: .95rem;
}
.wally-ai-insight {
    background: linear-gradient(135deg, #eff6ff 0%, #f0fdf4 100%);
    border: 1px solid #bfdbfe;
    border-left: 5px solid #2563eb;
    border-radius: 12px;
    padding: 14px 16px;
    margin: 12px 0;
    box-shadow: 0 4px 14px rgba(37, 99, 235, 0.06);
}
.wally-ai-insight-header {
    display: flex;
    align-items: center;
    gap: 8px;
    color: #1e40af;
    font-size: 0.95rem;
    margin-bottom: 4px;
}
.wally-ai-sparkle { font-size: 1.1rem; }
.wally-ai-insight-body {
    color: #1e293b;
    font-size: 0.88rem;
    line-height: 1.5;
}
.wally-alert {
    background: #fff7ed;
    border: 1px solid #fed7aa;
    border-left: 5px solid #b7791f;
    border-radius: 10px;
    padding: 12px 14px;
    color: #7c2d12;
}
.wally-page-footer {
    margin-top: 20px;
    padding: 12px 14px;
    border: 1px solid var(--wally-border);
    border-radius: 10px;
    background: rgba(255, 255, 255, 0.8);
    color: var(--wally-muted);
    font-size: .8rem;
    line-height: 1.45;
}

.wally-code-footer { color: #94a3b8; font-size: .66rem; line-height: 1.15; margin: 2px 0 10px 0; }
.wally-code-footer span { color: #64748b; font-weight: 800; margin-right: 5px; }
div[data-testid="stDataFrame"], [data-testid="stDataFrame"], .stDataFrame, div[data-testid="stTable"], .stTable {
    --gdg-bg-cell: #ffffff !important;
    --gdg-bg-cell-medium: #f8fafc !important;
    --gdg-bg-header: #f1f5f9 !important;
    --gdg-bg-header-has-focus: #e2e8f0 !important;
    --gdg-text-dark: #0f172a !important;
    --gdg-text-medium: #334155 !important;
    --gdg-text-light: #64748b !important;
    --gdg-text-header: #0f172a !important;
    --gdg-text-header-selected: #0f172a !important;
    --gdg-accent-color: #2563eb !important;
    --gdg-border-color: #cbd5e1 !important;
    --gdg-header-font-size: 1.10rem !important;
    --gdg-header-font-weight: 800 !important;
    --gdg-font-size: 0.96rem !important;
    background-color: #ffffff !important;
    color: #0f172a !important;
    font-size: .96rem !important;
    border: 1px solid var(--wally-border);
    border-radius: 12px;
    overflow: hidden;
    box-shadow: 0 4px 16px rgba(16, 24, 40, .045);
}
div[data-testid="stDataFrame"] canvas, div[data-testid="stDataFrame"] iframe {
    background-color: #ffffff !important;
}
table.dataframe, table.dataframe td, .stTable table, .stTable td {
    color: #0f172a !important;
    background-color: #ffffff !important;
}
table.dataframe th, .stTable th {
    background-color: #f1f5f9 !important;
    color: #0f172a !important;
}
div[data-testid="stDataFrame"] [role="columnheader"],
div[data-testid="stDataFrame"] [role="columnheader"] *,
div[data-testid="stDataFrame"] [data-testid="stHeader"] {
    font-size: 1.10rem !important;
    font-weight: 800 !important;
    color: #0f172a !important;
}
.stDownloadButton button, .stButton button {
    border-radius: 8px;
    border: 1px solid var(--wally-red);
    background: var(--wally-red);
    color: #ffffff;
    font-weight: 700;
    min-height: 38px;
    transition: all 0.2s ease;
}
.stDownloadButton button:hover, .stButton button:hover {
    border-color: #58142a;
    background: #58142a;
    color: #ffffff;
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(108, 28, 54, 0.25);
}
[data-testid="stMetric"] {
    background: var(--wally-surface);
    border: 1px solid var(--wally-border);
    border-radius: 12px;
    padding: 12px;
    box-shadow: var(--wally-shadow);
}
[data-testid="stExpander"] {
    border: 1px solid var(--wally-border);
    border-radius: 8px;
    background: #ffffff;
}
[data-testid="stSidebar"] [data-testid="stExpander"] {
    background: rgba(255, 255, 255, 0.045) !important;
    border: 1px solid rgba(255, 255, 255, 0.12) !important;
    border-radius: 10px !important;
    margin-bottom: 6px !important;
    overflow: hidden;
}
[data-testid="stSidebar"] [data-testid="stExpander"] details {
    background: transparent !important;
    border: none !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {
    background: rgba(255, 255, 255, 0.03) !important;
    color: #f8fafc !important;
    padding: 7px 10px !important;
    font-weight: 700 !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary:hover {
    background: rgba(255, 255, 255, 0.08) !important;
}
[data-testid="stSidebar"] [data-testid="stExpander"] summary svg {
    fill: #cbd5e1 !important;
    color: #cbd5e1 !important;
}
[data-testid="stSidebar"] [data-testid="stExpanderDetails"] {
    background: transparent !important;
    padding: 4px 8px 8px 8px !important;
}
[data-testid="stSidebar"] .stButton button,
[data-testid="stSidebar"] button[kind="secondary"],
[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] {
    background: rgba(255, 255, 255, 0.07) !important;
    border: 1px solid rgba(255, 255, 255, 0.12) !important;
    color: #f1f5f9 !important;
    justify-content: flex-start !important;
    text-align: left !important;
    padding: 5px 10px !important;
    min-height: 33px !important;
    border-radius: 8px !important;
    font-weight: 500 !important;
    box-shadow: none !important;
}
[data-testid="stSidebar"] .stButton button:hover,
[data-testid="stSidebar"] button[kind="secondary"]:hover,
[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"]:hover {
    background: rgba(255, 255, 255, 0.15) !important;
    border-color: rgba(255, 255, 255, 0.28) !important;
    color: #ffffff !important;
    transform: none !important;
    box-shadow: none !important;
}
[data-testid="stSidebar"] .stButton button[kind="primary"],
[data-testid="stSidebar"] button[kind="primary"],
[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #6c1c36 0%, #9d174d 100%) !important;
    border: 1px solid rgba(251, 207, 232, 0.38) !important;
    color: #ffffff !important;
    justify-content: flex-start !important;
    text-align: left !important;
    padding: 5px 10px !important;
    min-height: 33px !important;
    border-radius: 8px !important;
    font-weight: 750 !important;
    box-shadow: 0 3px 10px rgba(108, 28, 54, 0.35) !important;
}
[data-testid="stSidebar"] .stButton button p,
[data-testid="stSidebar"] .stButton button span {
    color: #f8fafc !important;
    font-size: 0.83rem !important;
}
[data-testid="stSidebar"] .stButton {
    margin-bottom: -6px;
}
div[data-testid="stDateInput"] input,
div[data-testid="stTextInput"] input,
div[data-testid="stNumberInput"] input {
    border-radius: 7px;
}
</style>
"""


PAGES = {
    "Resumen Ventas": dashboard_wally.render,
    "Asesores": asesores.render,
    "Existencias": existencias.render,
    "Gerencia Asesores": gerencia_asesores.render,
    "Gerencia Financiera": gerencia.render,
    "Gerencia Producto": gerencia.render_producto,
    "Diagnostico 360° Tienda": diagnostico_tienda.render,
    "Tráfico Cámaras": traffic.render,
    "Presupuesto": presupuesto.render,
    "Rotacion Derivada": rotacion_analisis.render,
    "Embarques y Coleccion": embarques.render,
    "Cumplimiento de Pedidos": cumplimiento_coleccion.render,
    "CRM": crm.render,
    "Traslados": traslados.render,
    "Auditoria": auditoria.render,
    "Reportes": reportes.render,
    "Mar-IA Agent": maria_agent.render,
    "Entrenamiento": training.render,
    "Configuracion": config_wally.render,
}

PAGE_VIEWS = {
    "Resumen Ventas": "dbo.VwFacturaConImpuesto",
    "Asesores": "dbo.VwFacturaConImpuesto | SQLite local: pto_vendedor",
    "Existencias": "dbo.VwExistencia",
    "Gerencia Asesores": "dbo.VwFacturaConImpuesto | SQLite local: pto_vendedor | dbo.VwColaboradoresTurno",
    "Gerencia Financiera": "dbo.VwFacturaConImpuesto",
    "Gerencia Producto": "dbo.VwFacturaConImpuesto | dbo.VwExistencia",
    "Diagnostico 360° Tienda": "dbo.VwFacturaConImpuesto | dbo.VwExistencia | dbo.VwClienteResumenCRM",
    "Tráfico Cámaras": "API ULUCU | SQLite local: ulucu_traffic_records | dbo.VwFacturaConImpuesto",
    "Presupuesto": "SQLite local: pto_sucursal | pto_vendedor | dbo.VwFacturaConImpuesto",
    "Rotacion Derivada": "dbo.VwFacturaConImpuesto | dbo.VwExistencia | dbo.VwEntradasInventario",
    "Embarques y Coleccion": "dbo.VwFacturaConImpuesto | dbo.VwExistencia",
    "Cumplimiento de Pedidos": "dbo.VwFacturaConImpuesto | dbo.VwExistencia | dbo.VwEntradasInventario | SQLite local: orders_pedido",
    "CRM": "dbo.VwClienteResumenCRM",
    "Traslados": "dbo.VwExistencia | SQLite local: traslado_prioridad_sucursal",
    "Auditoria": "dbo.vw_AuditoriaCambioVendedor",
    "Reportes": "dbo.VwFacturaConImpuesto | dbo.VwExistencia | dbo.VwEntradasInventario | SQLite local: pto_linea_sucursal",
    "Mar-IA Agent": "Vistas oficiales de Wally | SQLite local de memoria",
    "Entrenamiento": "SQLite local: semantic_dictionary | training_entries",
    "Configuracion": "SQLite local | .env | vistas oficiales | dbo.VwColaboradoresTurno",
}


ROLE_PAGES = {
    "Encargado Tienda": {
        "Resumen Ventas",
        "Asesores",
        "Gerencia Asesores",
        "Diagnostico 360° Tienda",
        "Tráfico Cámaras",
        "Existencias",
    },
    "Propietario": {
        "Resumen Ventas",
        "Asesores",
        "Gerencia Asesores",
        "Gerencia Financiera",
        "Gerencia Producto",
        "Diagnostico 360° Tienda",
        "Tráfico Cámaras",
        "Rotacion Derivada",
        "Existencias",
        "Embarques y Coleccion",
        "Cumplimiento de Pedidos",
        "CRM",
        "Traslados",
        "Auditoria",
        "Presupuesto",
        "Reportes",
        "Mar-IA Agent",
    },
    "SuperAdministrador": {
        "Resumen Ventas",
        "Asesores",
        "Gerencia Asesores",
        "Gerencia Financiera",
        "Gerencia Producto",
        "Diagnostico 360° Tienda",
        "Tráfico Cámaras",
        "Rotacion Derivada",
        "Existencias",
        "Embarques y Coleccion",
        "Cumplimiento de Pedidos",
        "CRM",
        "Traslados",
        "Auditoria",
        "Presupuesto",
        "Reportes",
        "Mar-IA Agent",
        "Entrenamiento",
        "Configuracion",
    }
}


NAV_GROUPS: list[tuple[str, list[str]]] = [
    (
        "📊 Ejecutivo",
        ["Resumen Ventas", "Gerencia Financiera", "Gerencia Producto", "Diagnostico 360° Tienda"],
    ),
    (
        "🛍️ Comercial y Tiendas",
        ["Asesores", "Gerencia Asesores", "Tráfico Cámaras", "Presupuesto", "CRM"],
    ),
    (
        "📦 Inventario y Colección",
        ["Existencias", "Rotacion Derivada", "Embarques y Coleccion", "Cumplimiento de Pedidos", "Traslados"],
    ),
    (
        "🛡️ Control y Reportes",
        ["Auditoria", "Reportes"],
    ),
    (
        "🤖 Mar-IA y Sistema",
        ["Mar-IA Agent", "Entrenamiento", "Configuracion"],
    ),
]


def _select_nav_page(item: str) -> None:
    st.session_state["active_page"] = item
    st.session_state["_last_query_page"] = item
    st.session_state["_nav_clicked"] = True
    st.query_params["page"] = item


def _render_grouped_sidebar_nav(allowed_pages: list[str], current_page: str) -> str:
    selected = st.session_state.get("active_page", current_page)
    if selected not in allowed_pages:
        selected = current_page

    grouped_seen: set[str] = set()
    sections: list[tuple[str, list[str]]] = []
    for label, candidates in NAV_GROUPS:
        items = [p for p in candidates if p in allowed_pages]
        if items:
            sections.append((label, items))
            grouped_seen.update(items)

    leftovers = [p for p in allowed_pages if p not in grouped_seen]
    if leftovers:
        sections.append(("📁 Otros", leftovers))

    for group_label, items in sections:
        with st.sidebar.expander(group_label, expanded=(selected in items)):
            for item in items:
                is_active = item == selected
                btn_label = f"▸ {item}" if is_active else item
                st.button(
                    btn_label,
                    key=f"nav_btn_{item}",
                    use_container_width=True,
                    type="primary" if is_active else "secondary",
                    on_click=_select_nav_page,
                    args=(item,),
                )
    return selected


def render_access_denied_screen() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    col1, col2, col3 = st.columns([1, 1.8, 1])
    with col2:
        st.markdown("<br><br><br>", unsafe_allow_html=True)
        
        username = st.session_state.get("username", "")
        if username == "sin_registro":
            username = ""
            
        if username:
            title = "Acceso Denegado"
            desc = f"Tu cuenta de Windows Server RDP <b>'{username}'</b> no está registrada en Wally4."
            extra_msg = "Contacta a un <b>SuperAdministrador</b> para que registre tu usuario y asigne tu rol desde el panel de la aplicación."
        else:
            title = "Detección SSO Fallida"
            desc = "No se pudo identificar automáticamente tu sesión de Windows Server."
            extra_msg = "Por favor asegúrate de estar ejecutando el navegador <b>dentro de tu sesión RDP (Escritorio Remoto)</b> en el servidor local."
            
        st.markdown(
            f"""
            <div style="background: white; padding: 35px 30px; border-radius: 16px; box-shadow: var(--wally-shadow); border: 1px solid var(--wally-border); text-align: center;">
                <div style="display: inline-grid; place-items: center; width: 65px; height: 65px; border-radius: 50%; background: #fee2e2; color: #dc2626; font-size: 30px; margin-bottom: 20px;">🔒</div>
                <h2 style="margin: 0; color: #b91c1c; font-weight: 800; font-size: 26px;">{title}</h2>
                <p style="color: var(--wally-ink); font-size: 15px; margin-top: 15px; line-height: 1.5;">{desc}</p>
                <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 15px; margin-top: 20px; font-size: 14px; color: var(--wally-muted); line-height: 1.5;">
                    {extra_msg}
                </div>
            </div>
            """,
            unsafe_allow_html=True
        )
        
        from services import db
        if not db.use_mock_data():
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("🔄 Reintentar Detección Automática", use_container_width=True):
                st.session_state.sso_attempted = False
                st.rerun()
                
            if "sso_debug" in st.session_state and st.session_state.sso_debug:
                st.markdown("<br>", unsafe_allow_html=True)
                with st.expander("🔍 Detalles de Auditoría Técnica SSO", expanded=True):
                    st.json(st.session_state.sso_debug)


def render_header() -> None:
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    st.sidebar.markdown(
        f"""
        <div class="wally-brand">
            <div class="wally-brand-mark">W</div>
            <div>
                <div class="wally-brand-title">{APP_NAME}</div>
                <div class="wally-brand-subtitle">Reportes, auditoria y Mar-IA</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    
    username = st.session_state.get("username", "")
    role = st.session_state.get("user_role", "")
    branch = st.session_state.get("user_branch", "")
    branch_display = f" | {branch}" if branch else ""
    
    st.sidebar.markdown(
        f"""
        <div class="wally-sidebar-status">
            <div><span>Usuario</span><strong>{username}</strong></div>
            <div><span>Rol</span><strong>{role}{branch_display}</strong></div>
            <div><span>Entorno</span><strong>{env_value('SQL_DATABASE', 'WallyBD')} · :{env_value('APP_PORT', '8504')} ({env_value('APP_ENV', 'production')})</strong></div>
        </div>
        <hr style="border:none;border-top:1px solid rgba(255,255,255,.10);margin:6px 0 10px 0;">
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    try:
        import pandas as pd
        pd.set_option("styler.render.max_elements", 5000000)
    except Exception:
        pass

    init_store()
    
    global ROLE_PAGES
    try:
        from services import db
        db_roles = db.load_role_pages()
        if db_roles:
            ROLE_PAGES.update(db_roles)
        ROLE_PAGES.setdefault("SuperAdministrador", set()).update(PAGES.keys())
    except Exception:
        pass
    
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
        st.session_state.username = ""
        st.session_state.user_role = ""
        st.session_state.user_branch = ""
        st.session_state.sso_attempted = False
        
    from services import db
    is_mock = db.use_mock_data()
    
    # 1. Realizar SSO real en producción si aún no se ha autenticado
    if not is_mock:
        if not st.session_state.authenticated and not st.session_state.sso_attempted:
            st.session_state.sso_attempted = True
            detected_user = db.detectar_usuario_sso_rdp()
            if detected_user:
                user_info = db.get_usuario_rol(detected_user)
                if user_info:
                    st.session_state.authenticated = True
                    st.session_state.username = user_info["WindowsUsername"]
                    st.session_state.user_role = user_info["Rol"]
                    st.session_state.user_branch = user_info["SucursalAsignada"]
                else:
                    st.session_state.username = detected_user
            st.rerun()
    else:
        # En modo simulado (MOCK local), autenticar automáticamente como SuperAdministrador
        if not st.session_state.authenticated:
            st.session_state.authenticated = True
            st.session_state.username = "administrator"
            st.session_state.user_role = "SuperAdministrador"
            st.session_state.user_branch = None

    if not st.session_state.authenticated:
        render_access_denied_screen()
        return

    render_header()
    
    role = st.session_state.user_role
    allowed_pages = [p for p in PAGES.keys() if p in ROLE_PAGES.get(role, set())]
    
    if not allowed_pages:
        st.error(f"El rol '{role}' no tiene páginas asignadas. Contacte a soporte.")
        return
        
    requested_page = st.query_params.get("page", allowed_pages[0])
    if requested_page not in allowed_pages:
        requested_page = allowed_pages[0]

    if st.session_state.pop("_nav_clicked", False):
        active_now = st.session_state.get("active_page", requested_page)
        if active_now not in allowed_pages:
            active_now = requested_page
        st.session_state["active_page"] = active_now
        st.session_state["_last_query_page"] = active_now
        if st.query_params.get("page") != active_now:
            st.query_params["page"] = active_now
    elif "active_page" not in st.session_state or st.session_state.get("_last_query_page") != requested_page:
        st.session_state["active_page"] = requested_page
        st.session_state["_last_query_page"] = requested_page

    page_name = _render_grouped_sidebar_nav(allowed_pages, st.session_state["active_page"])
    if st.query_params.get("page") != page_name:
        st.query_params["page"] = page_name
        st.session_state["_last_query_page"] = page_name
        
    st.sidebar.markdown("---")
    st.sidebar.caption("Datos desde WallyBD Mirror")
    
    if is_mock:
        st.sidebar.markdown("<br>", unsafe_allow_html=True)
        if st.sidebar.button("Reiniciar Simulación", use_container_width=True, type="secondary"):
            st.session_state.authenticated = False
            st.session_state.username = ""
            st.session_state.user_role = ""
            st.session_state.user_branch = ""
            st.query_params.clear()
            st.rerun()
        
    PAGES[page_name]()
    from services.ui import page_footer
    page_footer(PAGE_VIEWS[page_name])


try:
    from services import db
    db_roles = db.load_role_pages()
    if db_roles:
        ROLE_PAGES.update(db_roles)
except Exception:
    pass


if __name__ == "__main__":
    main()
