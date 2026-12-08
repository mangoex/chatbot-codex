from __future__ import annotations
"""FastAPI Client Router for multi-tenant customer-facing dashboard."""
import html
import json
import logging
import re
import os
import uuid
import csv
import secrets
import ipaddress
import openpyxl
import asyncio
from datetime import datetime, timezone
from urllib.parse import quote, urlparse
from fastapi import APIRouter, Request, Form, HTTPException, UploadFile, File, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from app import bot_control, db, config, auth, secure_store, meta_provider, prompt_assistant, pbd_validation, skill_runtime, calendar_client, file_parser
from app.knowledge_privacy import is_private_directory_title
from app.prompt_workspace import render_prompt_workspace
from app import prompt_changes, prompt_change_store, attention_routing, routing_v2

log = logging.getLogger("client-panel")
router = APIRouter(prefix="/client", tags=["client-portal"])

# Reusable icons for the client dashboard sidebar and tabs
ICONS = {
    "dashboard": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 13h8V3H3v10Z"/><path d="M13 21h8V11h-8v10Z"/><path d="M13 3h8v6h-8V3Z"/><path d="M3 21h8v-6H3v6Z"/></svg>',
    "wa": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>',
    "prompt": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
    "hours": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    "escalate": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>',
    "knowledge": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/></svg>',
    "integrations": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="9"/><rect x="14" y="3" width="7" height="5"/><rect x="14" y="12" width="7" height="9"/><rect x="3" y="16" width="7" height="5"/></svg>',
    "github": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 22v-4a4.8 4.8 0 0 0-1-3.5c3 0 6-2 6-5.5.08-1.25-.27-2.48-1-3.5.28-1.15.28-2.35 0-3.5 0 0-1 0-3 1.5a10.3 10.3 0 0 0-5.5 0C8.5 2 7.5 2 7.5 2a6.6 6.6 0 0 0 0 3.5A5.4 5.4 0 0 0 6.5 9c0 3.5 3 5.5 6 5.5-.39.49-.68 1.3-.8 2.1-.7.3-2.5.8-3.7-1 0 0-.7-1.2-2-1.3 0 0-1.3 0-.1.8 0 0 .9.4 1.5 2 0 0 .8 2.5 4.3 1.7V22"/></svg>',
    "out": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>',
    "success": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" class="green"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>',
    "error": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" class="red"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
    "chat": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v8Z"/></svg>',
    "leads": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "settings": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/></svg>',
    "templates": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><line x1="9" y1="9" x2="15" y2="9"/><line x1="9" y1="13" x2="15" y2="13"/><line x1="9" y1="17" x2="13" y2="17"/></svg>',
    "contacts": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/><circle cx="12" cy="8" r="2"/><path d="M12 11c-2 0-3 1-3 2v1h6v-1c0-1-1-2-3-2Z"/></svg>',
    "campaigns": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9Z"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/><path d="M2 10h4M18 10h4M4 5l2.5 2.5M17.5 7.5L20 5"/></svg>'
}

CLIENT_CSS = """
<style>
  @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800&family=Inter:wght@300;400;500;600;700&display=swap');

  :root {
    --bg: #f8fafc;
    --panel: #ffffff;
    --ink: #0f172a;
    --muted: #64748b;
    --line: #e2e8f0;
    --line-strong: #cbd5e1;
    --primary: #0d9488;
    --primary-dark: #0f766e;
    --primary-light: #ccfbf1;
    --amber: #d97706;
    --red: #e11d48;
    --blue: #2563eb;
    --green: #059669;
    --shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -2px rgba(0, 0, 0, 0.05);
    --font: 'Inter', system-ui, sans-serif;
    --font-display: 'Outfit', sans-serif;
    --transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
  }

  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font);
    -webkit-font-smoothing: antialiased;
  }
  
  .layout {
    display: grid;
    grid-template-columns: 260px 1fr;
    min-height: 100vh;
  }

  /* Sidebar styling */
  .sidebar {
    background: #0f172a;
    color: #e2e8f0;
    padding: 24px 18px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    height: 100vh;
    position: sticky;
    top: 0;
    z-index: 50;
    border-right: 1px solid rgba(255, 255, 255, 0.05);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 32px;
  }
  .brand-logo {
    width: 38px;
    height: 38px;
    background: var(--primary);
    color: white;
    font-family: var(--font-display);
    font-weight: 800;
    font-size: 16px;
    border-radius: 10px;
    display: grid;
    place-items: center;
    box-shadow: 0 4px 12px rgba(13, 148, 136, 0.3);
  }
  .brand-text strong {
    display: block;
    font-size: 16px;
    color: white;
    font-family: var(--font-display);
  }
  .brand-text span {
    font-size: 11px;
    color: #94a3b8;
  }
  .sidebar-nav {
    display: flex;
    flex-direction: column;
    gap: 6px;
    flex-grow: 1;
  }
  .sidebar-link {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 11px 14px;
    color: #94a3b8;
    font-size: 14px;
    font-weight: 500;
    border-radius: 8px;
    cursor: pointer;
    transition: var(--transition);
  }
  .sidebar-link:hover {
    background: rgba(255, 255, 255, 0.05);
    color: white;
  }
  .sidebar-link.active {
    background: var(--primary);
    color: white;
    font-weight: 600;
    box-shadow: 0 4px 12px rgba(13, 148, 136, 0.25);
  }
  .sidebar-link svg {
    width: 18px;
    height: 18px;
  }
  .sidebar-user-profile {
    margin-top: auto;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 12px;
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 10px;
  }
  .user-avatar {
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: var(--primary);
    color: white;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 13px;
    flex-shrink: 0;
  }
  .user-info {
    flex: 1;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }
  .user-info strong {
    color: white;
    font-size: 13px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .user-info span {
    color: #94a3b8;
    font-size: 11px;
  }
  .icon-btn {
    background: none;
    border: none;
    color: #94a3b8;
    cursor: pointer;
    padding: 4px;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: var(--transition);
    border-radius: 6px;
  }
  .icon-btn svg {
    width: 16px;
    height: 16px;
  }
  .icon-btn:hover {
    color: white;
    background: rgba(255, 255, 255, 0.1);
  }
  .icon-btn.logout:hover {
    color: var(--red);
    background: rgba(239, 68, 68, 0.1);
  }
  
  /* Main Content Area */
  .main-content {
    padding: 30px 40px;
    overflow-y: auto;
  }
  .header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    margin-bottom: 28px;
  }
  .header h1 {
    font-family: var(--font-display);
    font-size: 28px;
    font-weight: 800;
    margin: 0;
    color: var(--ink);
  }
  .header p {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 14px;
  }
  .header-actions {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  
  /* Badges & Widgets */
  .badge {
    display: inline-flex;
    align-items: center;
    padding: 4px 10px;
    border-radius: 9999px;
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.02em;
    background: #e2e8f0;
    color: #475569;
  }
  .badge.success { background: #d1fae5; color: #065f46; }
  .badge.warning { background: #fef3c7; color: #b45309; }
  .badge.danger { background: #ffe4e6; color: #9f1239; }
  .badge-toggle {
    transition: opacity 0.2s ease, transform 0.1s ease;
  }
  .badge-toggle:hover {
    opacity: 0.85;
    transform: translateY(-1px);
  }
  .badge-toggle:active {
    transform: translateY(0);
  }
  
  /* Tab Panel */
  .tab-panel {
    display: none;
    animation: fadeIn 0.2s ease-in-out;
  }
  .tab-panel.active {
    display: block;
  }
  @keyframes fadeIn {
    from { opacity: 0; transform: translateY(4px); }
    to { opacity: 1; transform: translateY(0); }
  }

  /* Grid Layouts */
  .grid-2 {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 24px;
  }
  .grid-3 {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 20px;
  }
  .grid-cards {
    display: grid;
    grid-template-columns: minmax(0, 1.4fr) minmax(280px, 0.8fr);
    gap: 24px;
  }

  /* UI Cards */
  .card {
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 12px;
    box-shadow: var(--shadow);
    padding: 24px;
    margin-bottom: 24px;
  }
  .card-header {
    margin-bottom: 18px;
  }
  .card-header h2 {
    font-family: var(--font-display);
    font-size: 18px;
    font-weight: 700;
    margin: 0;
    color: var(--ink);
  }
  .card-header p {
    font-size: 13px;
    color: var(--muted);
    margin: 4px 0 0;
  }
  
  /* KPI Widget */
  .kpi-card {
    background: white;
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 20px;
    box-shadow: var(--shadow);
    position: relative;
    overflow: hidden;
  }
  .kpi-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .kpi-value {
    font-family: var(--font-display);
    font-size: 28px;
    font-weight: 800;
    margin-top: 10px;
    color: var(--ink);
  }
  .kpi-status {
    font-size: 12px;
    margin-top: 6px;
    display: flex;
    align-items: center;
    gap: 4px;
  }
  
  /* Form elements */
  label {
    display: block;
    font-size: 13px;
    font-weight: 600;
    color: var(--ink);
    margin: 14px 0 6px;
  }
  input:not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="hidden"]), select, textarea {
    width: 100%;
    border: 1px solid var(--line-strong);
    border-radius: 8px;
    padding: 11px 13px;
    background: white;
    color: var(--ink);
    transition: var(--transition);
    outline: none;
  }
  input:not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]):not([type="hidden"]):focus, select:focus, textarea:focus {
    border-color: var(--primary);
    box-shadow: 0 0 0 3px rgba(13, 148, 136, 0.15);
  }
  .checkbox-group {
    display: flex;
    align-items: center;
    gap: 10px;
    margin: 12px 0;
  }
  .checkbox-group input {
    width: 18px;
    height: 18px;
    accent-color: var(--primary);
  }
  
  /* Buttons */
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    background: var(--ink);
    color: white;
    border: 1px solid var(--ink);
    border-radius: 8px;
    padding: 10px 18px;
    font-weight: 600;
    font-size: 13px;
    cursor: pointer;
    transition: var(--transition);
  }
  .btn:hover {
    background: #1e293b;
    border-color: #1e293b;
    transform: translateY(-1px);
    box-shadow: 0 4px 6px rgba(0,0,0,0.06);
  }
  .btn:active {
    transform: translateY(0);
  }
  .btn.primary-btn {
    background: var(--primary);
    border-color: var(--primary);
    box-shadow: 0 4px 10px rgba(13, 148, 136, 0.2);
  }
  .btn.primary-btn:hover {
    background: var(--primary-dark);
    border-color: var(--primary-dark);
  }
  .btn.secondary {
    background: white;
    color: var(--ink);
    border-color: var(--line-strong);
  }
  .btn.secondary:hover {
    background: #f8fafc;
  }
  .btn.whatsapp-btn {
    background: #128c7e;
    border-color: #128c7e;
    box-shadow: 0 4px 10px rgba(18, 140, 126, 0.2);
  }
  .btn.whatsapp-btn:hover {
    background: #075e54;
    border-color: #075e54;
  }
  .btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
    transform: none !important;
    box-shadow: none !important;
  }

  /* Table styling */
  table {
    width: 100%;
    border-collapse: collapse;
  }
  th, td {
    padding: 12px 16px;
    border-bottom: 1px solid var(--line);
    text-align: left;
  }
  th {
    background: #f8fafc;
    color: var(--muted);
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  tr:hover td {
    background: rgba(13, 148, 136, 0.01);
  }
  
  /* Alert banners */
  .notice-banner {
    padding: 12px 16px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 500;
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 8px;
    border: 1px solid transparent;
  }
  .notice-banner svg {
    width: 20px;
    height: 20px;
    flex-shrink: 0;
  }
  .notice-banner.success {
    background: #d1fae5;
    border-color: #a7f3d0;
    color: #065f46;
  }
  .notice-banner.error {
    background: #ffe4e6;
    border-color: #fecdd3;
    color: #9f1239;
  }
  
  /* Helper Classes */
  .muted-text { color: var(--muted); font-size: 13px; }
  .bold-text { font-weight: 600; }
  .sync-status { font-size: 12px; font-weight: 500; color: var(--muted); margin-top: 8px; }
  .sync-status.ok { color: var(--green); }
  .sync-status.err { color: var(--red); }
  
  /* Weekday Grid for Schedules */
  .weekday-row {
    display: grid;
    grid-template-columns: 140px 110px 1fr 1fr;
    gap: 16px;
    align-items: center;
    padding: 12px 8px;
    border-bottom: 1px solid var(--line);
  }
  .weekday-row:last-child {
    border-bottom: 0;
  }
  
  /* Prompt Assistant block */
  .prompt-workspace {
    display: grid;
    grid-template-columns: 1fr 1.2fr;
    gap: 20px;
  }
  .chat-bubble-container {
    max-height: 380px;
    overflow-y: auto;
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 12px;
    background: #f8fafc;
  }
  .bubble {
    max-width: 85%;
    padding: 10px 12px;
    border-radius: 8px;
    margin-bottom: 8px;
    font-size: 13px;
    line-height: 1.4;
  }
  .bubble.user {
    background: white;
    border: 1px solid var(--line);
  }
  .bubble.assistant {
    background: var(--primary-light);
    color: var(--primary-dark);
    margin-left: auto;
    border: 1px solid rgba(13, 148, 136, 0.1);
  }
  .bubble-meta {
    font-size: 10px;
    color: var(--muted);
    margin-bottom: 4px;
  }

  @media (max-width: 1024px) {
    .layout { grid-template-columns: 1fr; }
    .sidebar { height: auto; position: static; }
    .grid-2, .grid-cards, .prompt-workspace { grid-template-columns: 1fr; }
  }
  .password-wrapper {
    position: relative;
    display: flex;
    align-items: center;
    width: 100%;
  }
  .password-wrapper input {
    padding-right: 40px !important;
  }
  .password-toggle {
    position: absolute;
    right: 10px;
    background: none;
    border: none;
    cursor: pointer;
    color: var(--muted);
    padding: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: var(--transition);
    z-index: 10;
  }
  .password-toggle:hover {
    color: var(--primary);
  }

  /* Scrollbar styling */
  ::-webkit-scrollbar { width: 6px; height: 6px; }
  ::-webkit-scrollbar-track { background: transparent; }
  ::-webkit-scrollbar-thumb { background: #cbd5e1; border-radius: 999px; }
  ::-webkit-scrollbar-thumb:hover { background: #94a3b8; }

  /* Chatwoot Layout */
  .chatwoot-layout {
    display: grid;
    grid-template-columns: 300px 1fr 280px;
    height: calc(100vh - 220px);
    background: white;
    border: 1px solid var(--line);
    border-radius: 12px;
    overflow: hidden;
    box-shadow: var(--shadow);
    margin-top: 14px;
  }
  .chat-sidebar, .chat-main, .chat-crm {
    min-height: 0;
  }
  .chat-sidebar {
    border-right: 1px solid var(--line);
    background: #f8fafc;
    display: flex;
    flex-direction: column;
  }
  .chat-sidebar-header {
    padding: 16px;
    border-bottom: 1px solid var(--line);
    font-weight: 700;
    font-size: 15px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .chat-list {
    overflow-y: auto;
    flex: 1;
  }
  .chat-item {
    padding: 14px 16px;
    border-bottom: 1px solid var(--line);
    cursor: pointer;
    transition: var(--transition);
    text-decoration: none;
    display: block;
    color: inherit;
  }
  .chat-item:hover { background: rgba(13, 148, 136, 0.05); }
  .chat-item.active { background: white; border-left: 3px solid var(--primary); }
  .chat-item-header { display: flex; justify-content: space-between; margin-bottom: 4px; align-items: center; }
  .chat-item-name { font-weight: 600; color: var(--ink); font-size: 14px; }
  .chat-item-time { font-size: 11px; color: var(--muted); }
  .chat-item-preview { font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  
  .chat-main {
    display: flex;
    flex-direction: column;
    background: white;
  }
  .chat-header {
    padding: 16px 20px;
    border-bottom: 1px solid var(--line);
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .chat-avatar {
    width: 36px; height: 36px; border-radius: 50%; background: var(--primary-light); color: var(--primary-dark);
    display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 14px;
  }
  .chat-header-info { display: flex; flex-direction: column; }
  .chat-header-info strong { font-size: 15px; }
  .chat-header-info small { color: var(--muted); font-size: 12px; }
  .chat-messages {
    flex: 1;
    overflow-y: auto;
    padding: 20px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    background: #f8fafc;
  }
  .chat-crm {
    border-left: 1px solid var(--line);
    background: white;
    padding: 20px;
    overflow-y: auto;
  }
  .crm-section { margin-bottom: 24px; }
  .crm-section h3 { font-size: 11px; text-transform: uppercase; color: var(--muted); font-weight: 700; margin: 0 0 12px 0; letter-spacing: 0.05em; }

  .bubble {
    max-width: min(720px, 85%);
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid var(--line);
    background: white;
    box-shadow: 0 2px 4px rgba(0,0,0,0.02);
  }
  .bubble.assistant { margin-left: auto; background: #ccfbf1; border-color: #99f6e4; color: var(--primary-dark); }
  .bubble .meta { font-size: 11px; color: var(--muted); margin-bottom: 6px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.02em; }

  .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
  .tabs a {
    border: 1px solid var(--line);
    background: white;
    border-radius: 8px;
    padding: 8px 12px;
    font-size: 13px;
    font-weight: 500;
    color: var(--muted);
    text-decoration: none;
    transition: var(--transition);
  }
  .tabs a:hover { border-color: var(--line-strong); color: var(--ink); }
  .tabs a.active { background: var(--ink); border-color: var(--ink); color: white; font-weight: 600; }

  .b-en_progreso, .b-pendiente { background: #fef3c7; color: #b45309; }
  .b-calificado, .b-resuelto { background: #d1fae5; color: #065f46; }
  .b-descalificado, .b-urgente { background: #ffe4e6; color: #9f1239; }

  /* Modal overlay and content styles */
  .modal-overlay {
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: rgba(15, 23, 42, 0.6);
    backdrop-filter: blur(4px);
    display: none;
    justify-content: center;
    align-items: center;
    z-index: 1000;
    opacity: 0;
    transition: opacity 0.2s ease-in-out;
  }
  .modal-overlay.active {
    display: flex;
    opacity: 1;
  }
  .modal-content {
    background: white;
    border-radius: 12px;
    width: 90%;
    max-width: 550px;
    box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1), 0 10px 10px -5px rgba(0, 0, 0, 0.04);
    overflow: hidden;
    transform: translateY(20px);
    transition: transform 0.2s ease-in-out;
  }
  .modal-overlay.active .modal-content {
    transform: translateY(0);
  }
  .modal-header {
    padding: 16px 20px;
    border-bottom: 1px solid var(--line);
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .modal-header h3 {
    margin: 0;
    font-family: var(--font-display);
    font-weight: 700;
    font-size: 18px;
    color: var(--ink);
  }
  .modal-body {
    padding: 20px;
  }
  .modal-footer {
    padding: 12px 20px;
    background: #f8fafc;
    border-top: 1px solid var(--line);
    display: flex;
    justify-content: flex-end;
    gap: 8px;
  }
  .modal-close-btn {
    background: none;
    border: none;
    font-size: 24px;
    cursor: pointer;
    color: var(--muted);
    line-height: 1;
    padding: 0;
  }
  .modal-close-btn:hover {
    color: var(--ink);
  }
</style>
"""

def _require_client_login(request: Request) -> dict:
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=302, headers={"Location": "/admin/login"})
    csrf_token = request.session.setdefault("_csrf_token", secrets.token_urlsafe(32))
    session = {
        "user": user,
        "role": request.session.get("role", "client_viewer"),
        "client_id": request.session.get("client_id"),
        "user_id": request.session.get("user_id"),
        "name": request.session.get("name") or user,
        "_csrf_token": csrf_token,
    }
    if session["role"] == "agency_admin" and not session["client_id"]:
        # Superadmin preview: fallback to first client if none in session
        pass
    elif not session["client_id"]:
        raise HTTPException(status_code=403, detail="Sesión inválida: sin cliente asignado.")
    return session

async def _require_bot_access(session: dict, bot_id: int) -> dict:
    bot = await db.get_bot(bot_id)
    if not bot:
        raise HTTPException(status_code=404, detail="Bot no encontrado")
    if session.get("role") != "agency_admin" and bot.get("client_id") != session.get("client_id"):
        raise HTTPException(status_code=403, detail="Sin acceso a este bot")
    return bot

async def _require_bot_editor(session: dict, bot_id: int) -> dict:
    bot = await _require_bot_access(session, bot_id)
    if session.get("role") in ("agency_admin", "client_admin"):
        return bot
    raise HTTPException(status_code=403, detail="Tu rol es de solo lectura. No puedes modificar este bot.")

async def _first_allowed_bot(session: dict) -> dict | None:
    client_id = session.get("client_id")
    bots = await db.list_bots(client_id=client_id, limit=1)
    return bots[0] if bots else None

def _fmt_dt(value: datetime | None) -> str:
    return value.strftime("%d/%m/%Y %H:%M") if value else "-"


def _clip(value: str | None, size: int = 160) -> str:
    text = (value or "").strip()
    return text if len(text) <= size else text[: size - 1].rstrip() + "..."


def _wa_link(wa_id: str) -> str:
    return f"https://wa.me/{html.escape(wa_id)}"


def _display_name(name: str | None, wa_id: str) -> str:
    clean = (name or "").strip()
    invalid_terms = (
        "quien", "quien toma", "toma", "decision", "decisión", "dueno",
        "dueño", "negocio", "empresa", "encargado", "responsable",
    )
    if not clean or any(term in clean.lower() for term in invalid_terms):
        return wa_id
    return clean


def _github_config_from_form(
    mode: str,
    owner: str,
    repo: str,
    branch: str,
    base_path: str,
    prompt_path: str,
    constitution_path: str,
    knowledge_path: str,
    sync_direction: str,
) -> dict:
    clean_mode = mode.strip() or "humanio_managed"
    if clean_mode not in {"humanio_managed", "client_owned"}:
        clean_mode = "humanio_managed"
    clean_sync = sync_direction.strip() or "panel_to_github"
    if clean_sync not in {"panel_to_github", "github_to_panel", "bidirectional_manual"}:
        clean_sync = "panel_to_github"
    return {
        "mode": clean_mode,
        "owner": owner.strip(),
        "repo": repo.strip(),
        "branch": branch.strip() or "main",
        "base_path": base_path.strip() or "clients/{client_slug}",
        "prompt_path": prompt_path.strip() or "prompts/master.md",
        "constitution_path": constitution_path.strip() or "docs/pbd/constitucion.md",
        "knowledge_path": knowledge_path.strip() or "docs/pbd",
        "sync_direction": clean_sync,
    }


def _layout(title: str, body: str, session: dict, active_tab: str = "inicio", notice: str = "", bots_list: list = [], selected_bot_id: int | None = None, chatwoot_enabled: bool = False, cw_base_url: str = "", cw_account: str = "") -> str:
    csrf_token = session.setdefault("_csrf_token", secrets.token_urlsafe(32))
    bot_options = "".join(
        f'<option value="{b["id"]}" {"selected" if b["id"] == selected_bot_id else ""}>{html.escape(b["name"])}</option>'
        for b in bots_list
    )
    
    sidebar_links = [
        ("inicio", "Inicio", ICONS["dashboard"]),
        ("conversations", "Conversaciones", ICONS["chat"]),
        ("crm", "CRM de Leads", ICONS["leads"]),
        ("contacts", "Contactos", ICONS["contacts"]),
        ("campaigns", "Campañas", ICONS["campaigns"]),
        ("whatsapp", "Conectar WhatsApp", ICONS["wa"]),
        ("prompt", "Comportamiento (IA)", ICONS["prompt"]),
        ("hours", "Horarios", ICONS["hours"]),
        ("escalate", "Reglas de Escalado", ICONS["escalate"]),
        ("knowledge", "Base de Conocimiento", ICONS["knowledge"]),
        ("templates", "Plantillas", ICONS["templates"]),
        ("integrations", "Integraciones", ICONS["integrations"]),
        ("gateway", "Modo Gateway", ICONS["integrations"]),
        ("github", "GitHub", ICONS["github"]),
    ]
    
    links_html = ""
    for key, label, icon in sidebar_links:
        if key == "conversations" and chatwoot_enabled and cw_base_url and cw_account:
            cw_url = f"{cw_base_url.rstrip('/')}/app/accounts/{cw_account}/dashboard"
            links_html += f'<a href="{cw_url}" target="_blank" class="sidebar-link" style="text-decoration: none;">{icon}<span>Chatwoot ↗</span></a>'
        else:
            links_html += f'<div class="sidebar-link {"active" if key == active_tab else ""}" onclick="switchTab(\'{key}\')">{icon}<span>{label}</span></div>'
    
    selector_html = ""
    if len(bots_list) > 1:
        selector_html = f"""
        <div style="margin-bottom: 20px;">
          <label style="color:#94a3b8; font-size:12px; margin-top:0;">Seleccionar Bot</label>
          <select id="sidebarBotSelector" onchange="changeActiveBot(this.value)" style="background:#1e293b; color:white; border-color:rgba(255,255,255,0.1); font-size:13px; padding:8px 10px;">
            {bot_options}
          </select>
        </div>
        """

    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)} - Asistto</title>
  {CLIENT_CSS}
  <script>
    function togglePasswordVisibility(btn) {{
      const input = btn.previousElementSibling;
      if (input.type === "password") {{
        input.type = "text";
        btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"></path><line x1="1" y1="1" x2="23" y2="23"></line></svg>`;
      }} else {{
        input.type = "password";
        btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>`;
      }}
    }}
    document.addEventListener("submit", function(event) {{
      const form = event.target;
      if (!form || String(form.method || "").toLowerCase() !== "post") return;
      try {{
        const actionUrl = new URL(form.action || window.location.href);
        actionUrl.searchParams.set("csrf_token", "{html.escape(csrf_token)}");
        form.action = actionUrl.pathname + actionUrl.search;
      }} catch (e) {{}}
      if (form.querySelector('input[name="csrf_token"]')) return;
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "csrf_token";
      input.value = "{html.escape(csrf_token)}";
      form.appendChild(input);
    }});
  </script>
</head>
<body>
  <div class="layout">
    <aside class="sidebar">
      <div>
        <div class="brand">
          <div class="brand-logo">AH</div>
          <div class="brand-text">
            <strong>Asistto</strong>
            <span>by Humanio</span>
          </div>
        </div>
        <div style="padding: 0 16px; margin: -10px 0 16px; font-size: 11px; color: #94a3b8;">
          ID del Bot: <strong style="color: #38bdf8;">{selected_bot_id}</strong>
        </div>
        {selector_html}
        <nav class="sidebar-nav">
          {links_html}
        </nav>
      </div>
      <div class="sidebar-user-profile">
        <div class="user-avatar">{html.escape(session.get("name", "Usuario")[:2].upper())}</div>
        <div class="user-info" title="{html.escape(session.get("name", "Usuario"))}">
          <strong>{html.escape(session.get("name", "Usuario"))}</strong>
          <span style="display:flex; align-items:center; gap:4px; margin-top:2px;">
             Configuración <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:12px; height:12px;"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"></path><circle cx="12" cy="12" r="3"></circle></svg>
          </span>
        </div>
        <form method="post" action="/admin/logout" style="margin: 0; display: flex;">
          <input type="hidden" name="csrf_token" value="{html.escape(csrf_token)}">
          <button class="icon-btn logout" type="submit" title="Cerrar sesión" style="color:var(--red);"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:18px;height:18px;"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path><polyline points="16 17 21 12 16 7"></polyline><line x1="21" y1="12" x2="9" y2="12"></line></svg></button>
        </form>
      </div>
    </aside>
    <main class="main-content">
      {notice}
      {body}
    </main>
  </div>
  
  <script>
    function switchTab(tabId) {{
      // Update sidebar links
      document.querySelectorAll('.sidebar-link').forEach(link => {{
        link.classList.remove('active');
        const onclickAttr = link.getAttribute('onclick');
        if (onclickAttr && onclickAttr.includes(tabId)) {{
          link.classList.add('active');
        }}
      }});
      // Update tab panels
      document.querySelectorAll('.tab-panel').forEach(panel => {{
        panel.classList.remove('active');
      }});
      const activePanel = document.getElementById('panel-' + tabId);
      if (activePanel) {{
        activePanel.classList.add('active');
      }}
      
      // Auto-scroll chat messages if switching to conversations tab
      if (tabId === 'conversations') {{
        const chatMessages = document.querySelector('.chat-messages');
        if (chatMessages) {{
          chatMessages.scrollTop = chatMessages.scrollHeight;
        }}
      }}
      
      // Save tab to URL state
      const url = new URL(window.location.href);
      url.searchParams.set("tab", tabId);
      window.history.replaceState(null, "", url);
    }}
    
    function changeActiveBot(botId) {{
      const url = new URL(window.location.href);
      url.searchParams.set("bot_id", botId);
      window.location.href = url.toString();
    }}
    
    // Auto-activate tab from URL parameters
    window.addEventListener('DOMContentLoaded', () => {{
      const params = new URLSearchParams(window.location.search);
      const tab = params.get("tab") || "inicio";
      switchTab(tab);
      
      // Auto-scroll chat messages on load
      const chatMessages = document.querySelector('.chat-messages');
      if (chatMessages) {{
        chatMessages.scrollTop = chatMessages.scrollHeight;
      }}
    }});

    // Auto-refresh chat list and messages in background (Conversations tab)
    setInterval(async () => {{
      if (document.hidden) return;
      
      const chatLayout = document.querySelector('.chatwoot-layout');
      if (!chatLayout || chatLayout.offsetParent === null) return;
      
      try {{
        const response = await fetch(window.location.href, {{
          headers: {{ "X-Asistto-Poll": "1" }}
        }});
        if (response.ok) {{
          const html = await response.text();
          const parser = new DOMParser();
          const doc = parser.parseFromString(html, 'text/html');
          
          const newChatList = doc.querySelector('.chat-list');
          const currentChatList = document.querySelector('.chat-list');
          if (newChatList && currentChatList) {{
            if (currentChatList.innerHTML !== newChatList.innerHTML) {{
              currentChatList.innerHTML = newChatList.innerHTML;
            }}
          }}
          
          const newMessages = doc.querySelector('.chat-messages');
          const currentMessages = document.querySelector('.chat-messages');
          if (newMessages && currentMessages) {{
            if (currentMessages.innerHTML !== newMessages.innerHTML) {{
              const hadNewMessages = newMessages.children.length !== currentMessages.children.length;
              const wasAtBottom = currentMessages.scrollHeight - currentMessages.scrollTop <= currentMessages.clientHeight + 100;
              
              currentMessages.innerHTML = newMessages.innerHTML;
              
              if (hadNewMessages && wasAtBottom) {{
                currentMessages.scrollTop = currentMessages.scrollHeight;
              }}
            }}
          }}
          
          const newCrm = doc.querySelector('.chat-crm');
          const currentCrm = document.querySelector('.chat-crm');
          if (newCrm && currentCrm) {{
            if (currentCrm.innerHTML !== newCrm.innerHTML) {{
              currentCrm.innerHTML = newCrm.innerHTML;
            }}
          }}

          const newHeader = doc.querySelector('.chat-header');
          const currentHeader = document.querySelector('.chat-header');
          if (newHeader && currentHeader) {{
            if (currentHeader.innerHTML !== newHeader.innerHTML) {{
              currentHeader.innerHTML = newHeader.innerHTML;
            }}
          }}
        }}
      }} catch (err) {{
        console.error("Error refreshing conversations:", err);
      }}
    }}, 4000);
  </script>
</body>
</html>"""

@router.get("/app", response_class=HTMLResponse)
async def client_app(
    request: Request,
    bot_id: int | None = None,
    tab: str = "inicio",
    saved: str | None = None,
    wa_id: str | None = None,
    status: str = "en_progreso",
    search_q: str | None = None,
    tag_q: str | None = None,
    cpage: int = 1,
    map_file: str | None = None,
    imported: int | None = None,
    deleted: int | None = None,
    broadcast_selected: str | None = None,
):
    session = _require_client_login(request)
    client_id = session.get("client_id")
    csrf_token = session.get("_csrf_token") or ""
    
    # Query client's bots
    bots = await db.list_bots(client_id=client_id, limit=50)
    if not bots:
        csrf_token = session.get("_csrf_token") or ""
        return HTMLResponse(
            f"""<!doctype html>
            <html><head><title>Bienvenido a Asistto</title>{CLIENT_CSS}</head>
            <body style="background:#f8fafc; display:grid; place-items:center; min-height:100vh; padding:20px;">
              <div class="card" style="max-width:480px; text-align:center;">
                <div class="brand-logo" style="margin:0 auto 16px; width:48px; height:48px; font-size:18px;">AH</div>
                <h1 style="font-family:Outfit; font-size:24px; font-weight:800;">¡Bienvenido a Asistto!</h1>
                <p class="muted-text" style="margin-top:10px;">Tu cuenta está activa, pero aún no tienes ningún bot de WhatsApp configurado. Por favor, contacta a tu ejecutivo de cuenta para dar de alta tu primer bot y comenzar.</p>
                <form action="/admin/logout" method="post" style="margin-top:20px;">
                  <input type="hidden" name="csrf_token" value="{html.escape(csrf_token)}">
                  <button class="btn secondary" type="submit">Cerrar Sesión</button>
                </form>
              </div>
            </body></html>"""
        )
    
    selected_bot = None
    if bot_id:
        # Validate bot access
        try:
            selected_bot = await _require_bot_access(session, bot_id)
        except Exception:
            pass
            
    if not selected_bot:
        selected_bot = bots[0]
        bot_id = int(selected_bot["id"])
        
    # Notice banners
    notice_html = ""
    if saved == "1":
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Configuración guardada correctamente.</div>'
    elif saved == "reindexed":
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Base de conocimiento reindexada correctamente.</div>'
    elif saved == "reindexed_partial":
        notice_html = f'<div class="notice-banner warning">{ICONS["error"]} La reindexación terminó con documentos parciales o fallidos. Revisa el estado de cada documento.</div>'
    elif saved == "err_reindex":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} No fue posible reindexar la base de conocimiento.</div>'
    elif saved == "chatwoot_api_only":
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Conexión API validada. Falta guardar el Webhook Signing Secret para completar la conexión bidireccional.</div>'
    elif saved == "grok_perm_updated":
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Permisos de Grok Bot para campañas actualizados correctamente.</div>'
    elif saved == "err_grok_not_configured":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} Debes configurar primero la integración de Grok Bot en la pestaña Integraciones antes de habilitar permisos.</div>'
    elif saved == "err":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} Ocurrió un error. Revisa los datos.</div>'

    elif saved and saved.startswith("err_"):
        import urllib.parse
        decoded_msg = urllib.parse.unquote(saved[4:])
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} {html.escape(decoded_msg)}</div>'
    elif saved == "err_parse":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} Error al leer o procesar el archivo. Asegúrate de que no esté dañado y sea de un tipo compatible (PDF, DOCX, MD, XLSX, CSV).</div>'
    elif saved == "err_ext":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} Formato de archivo invalido. Solo se admiten archivos .csv y .xlsx.</div>'
    elif saved == "err_num":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} El número de teléfono ingresado no es válido. Debe contener solo números y el prefijo de país.</div>'
    elif saved == "err_file_expired":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} El archivo temporal ha expirado o no se encuentra. Intenta subirlo de nuevo.</div>'
    elif saved == "err_file_too_large":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} El archivo excede el limite permitido para este panel.</div>'
    elif saved == "err_no_recipients":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} No hay destinatarios seleccionados o válidos para iniciar el envío masivo.</div>'
    elif saved == "err_confirm":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} Confirma el envio escribiendo CONFIRMAR antes de iniciar la campana.</div>'
    elif saved == "err_campaign_limit":
        notice_html = f'<div class="notice-banner error">{ICONS["error"]} La campana supera el limite de destinatarios permitido para este entorno.</div>'
    elif imported is not None:
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Se importaron con éxito {imported} contactos al directorio.</div>'
    elif deleted is not None:
        notice_html = f'<div class="notice-banner success">{ICONS["success"]} Se eliminaron {deleted} contactos correctamente.</div>'

    # 1. FETCH STATE
    req_headers = getattr(request, "headers", {}) or {}
    forwarded_host = req_headers.get("x-forwarded-host")
    forwarded_proto = req_headers.get("x-forwarded-proto", "https")
    if forwarded_host:
        effective_base_url = f"{forwarded_proto}://{forwarded_host}".rstrip("/")
    else:
        host = req_headers.get("host")
        if host and not host.startswith(("localhost", "127.0.0.1")):
            req_url = getattr(request, "url", None)
            proto = req_headers.get("x-forwarded-proto") or (req_url.scheme if req_url else None) or "https"
            effective_base_url = f"{proto}://{host}".rstrip("/")
        elif config.WEBHOOK_DOMAIN and "bot.humanio.digital" not in config.WEBHOOK_DOMAIN:
            effective_base_url = config.WEBHOOK_DOMAIN.rstrip("/")
        else:
            effective_base_url = "https://asistto.bots2.me"

    # WhatsApp config
    wa_row = await db.get_bot_whatsapp_number(bot_id)
    wa_info = wa_row or {}
    admin_phone_rows = await db.list_bot_admin_phones(bot_id)
    admin_phone_numbers = [row["phone_number"] for row in admin_phone_rows]
    admin_phone_numbers_text = "\n".join(admin_phone_numbers)
    
    meta_app_id = (wa_info.get("meta_app_id") or config.META_APP_ID or "").strip()
    meta_config_id = (wa_info.get("meta_config_id") or config.META_CONFIG_ID or "").strip()
    meta_missing = []
    if not meta_app_id:
        meta_missing.append("META_APP_ID")
    if not meta_config_id:
        meta_missing.append("META_CONFIG_ID")
    meta_ready = len(meta_missing) == 0
    meta_missing_str = ", ".join(meta_missing)
    
    # Check if access token is actually saved
    integration = await db.get_active_bot_integration(bot_id, "whatsapp_cloud")
    access_token_val = ""
    if integration:
        encrypted = await db.get_integration_secret_values(int(integration["id"]))
        for name in ("access_token", "whatsapp_access_token", "token"):
            enc_val = encrypted.get(name)
            if enc_val:
                dec = secure_store.decrypt_secret(enc_val)
                if dec:
                    access_token_val = dec
                    break
    has_token = bool(access_token_val)
    
    # Active prompt and PBD docs
    prompt_row = await db.get_active_bot_prompt(bot_id)
    current_prompt_content = (prompt_row.get("content") or "") if prompt_row else ""
    
    # Business Hours Skill
    hours_skill = await db.get_bot_skill(bot_id, "business_hours")
    hours_config = (hours_skill.get("config") or {}) if hours_skill else {}
    hours_enabled = hours_skill.get("enabled", True) if hours_skill else True
    
    # Escalation Skill
    escalate_skill = await db.get_bot_skill(bot_id, "escalation")
    escalate_config = (escalate_skill.get("config") or {}) if escalate_skill else {}
    escalate_enabled = escalate_skill.get("enabled", True) if escalate_skill else True
    
    # Knowledge docs
    knowledge_docs = await db.list_bot_knowledge(bot_id, active_only=True)
    try:
        knowledge_stats = await db.get_bot_knowledge_index_stats(bot_id)
    except Exception:
        log.warning("No se pudo leer diagnóstico RAG para bot %s", bot_id)
        knowledge_stats = {}
    for doc in knowledge_docs:
        doc.update(knowledge_stats.get(int(doc["id"]), {}))
    
    # Integrations
    calendar_status = await calendar_client.runtime_status(bot_id)
    calendar_config = {}
    calendar_client_secret_val = ""
    calendar_refresh_token_val = ""
    calendar_integration = await db.get_active_bot_integration(bot_id, "google_calendar")
    if calendar_integration:
        calendar_config = calendar_integration.get("config") or {}
        cal_secrets = await db.get_integration_secret_values(int(calendar_integration["id"]))
        calendar_client_secret_val = (
            secure_store.decrypt_secret(cal_secrets.get("client_secret") or cal_secrets.get("google_client_secret") or "")
            or ""
        )
        calendar_refresh_token_val = (
            secure_store.decrypt_secret(cal_secrets.get("refresh_token") or cal_secrets.get("google_refresh_token") or "")
            or ""
        )
        
    api_integration = await db.get_active_bot_integration(bot_id, "external_api")
    api_config = {}
    api_secrets = []
    api_secret_values = {}
    if api_integration:
        api_config = api_integration.get("config") or {}
        api_secrets = await db.list_integration_secrets(int(api_integration["id"]))
        api_secret_values = await db.get_integration_secret_values(int(api_integration["id"]))
        
    chatwoot_integration = await db.get_bot_integration_by_type(bot_id, "chatwoot")
    chatwoot_config = {}
    chatwoot_enabled = False
    chatwoot_token_saved = False
    chatwoot_webhook_secret_saved = False
    chatwoot_token_val = ""
    chatwoot_webhook_secret_val = ""
    chatwoot_verified = False
    cw_account = ""
    cw_base_url = ""
    if chatwoot_integration:
        chatwoot_config = chatwoot_integration.get("config") or {}
        chatwoot_enabled = chatwoot_integration.get("enabled", False)
        chatwoot_verified = bool(chatwoot_config.get("verified"))
        enc_secrets = await db.get_integration_secret_values(int(chatwoot_integration["id"]))
        chatwoot_token_saved = "api_token" in enc_secrets
        chatwoot_webhook_secret_saved = "webhook_secret" in enc_secrets
        chatwoot_token_val = secure_store.decrypt_secret(enc_secrets.get("api_token") or "") or (
            "********" if chatwoot_token_saved else ""
        )
        chatwoot_webhook_secret_val = secure_store.decrypt_secret(enc_secrets.get("webhook_secret") or "") or (
            "********" if chatwoot_webhook_secret_saved else ""
        )
    chatwoot_ready = (
        chatwoot_enabled
        and chatwoot_verified
        and chatwoot_token_saved
        and chatwoot_webhook_secret_saved
    )

    # Grok Bot integration
    grok_integration = await db.get_bot_integration_by_type(bot_id, "grok_bot")
    grok_config = {}
    grok_enabled = False
    grok_auth_saved = False
    grok_webhook_secret_saved = False
    grok_auth_val = ""
    grok_webhook_secret_val = ""
    if grok_integration:
        grok_config = grok_integration.get("config") or {}
        grok_enabled = grok_integration.get("enabled", False)
        enc_secrets = await db.get_integration_secret_values(int(grok_integration["id"]))
        grok_auth_saved = "auth_header" in enc_secrets
        grok_webhook_secret_saved = "webhook_secret" in enc_secrets
        grok_auth_val = secure_store.decrypt_secret(enc_secrets.get("auth_header") or "") or (
            "********" if grok_auth_saved else ""
        )
        grok_webhook_secret_val = secure_store.decrypt_secret(enc_secrets.get("webhook_secret") or "") or (
            "********" if grok_webhook_secret_saved else ""
        )
    grok_ready = grok_enabled and bool(grok_config.get("webhook_url")) and grok_webhook_secret_saved
    grok_allow_campaigns = grok_config.get("allow_campaigns", True) if grok_integration else True
    grok_handle_inbound = grok_config.get("handle_inbound", False) if grok_integration else False
        
    # Agente Externo (POS / Bot Personalizado) integration
    external_agent_integration = await db.get_bot_integration_by_type(bot_id, "external_agent")
    external_agent_config = {}
    external_agent_enabled = False
    external_agent_auth_saved = False
    external_agent_webhook_secret_saved = False
    external_agent_auth_val = ""
    external_agent_webhook_secret_val = ""
    if external_agent_integration:
        external_agent_config = external_agent_integration.get("config") or {}
        external_agent_enabled = external_agent_integration.get("enabled", False)
        enc_secrets = await db.get_integration_secret_values(int(external_agent_integration["id"]))
        external_agent_auth_saved = "auth_header" in enc_secrets
        external_agent_webhook_secret_saved = "webhook_secret" in enc_secrets
        external_agent_auth_val = secure_store.decrypt_secret(enc_secrets.get("auth_header") or "") or (
            "********" if external_agent_auth_saved else ""
        )
        external_agent_webhook_secret_val = secure_store.decrypt_secret(enc_secrets.get("webhook_secret") or "") or (
            "********" if external_agent_webhook_secret_saved else ""
        )
    external_agent_ready = (
        external_agent_enabled
        and bool(external_agent_config.get("webhook_url"))
        and external_agent_webhook_secret_saved
    )
    external_agent_handle_inbound = (
        external_agent_config.get("handle_inbound", True)
        if external_agent_integration
        else True
    )

    # Routing Rules integration

    routing_integration = await db.get_bot_integration_by_type(bot_id, "routing_rules")
    routing_config = {}
    routing_enabled = False
    routing_secrets = {}
    routing_token_saved = False
    routing_webhook_auth_token_val = ""
    if routing_integration:
        routing_config = routing_integration.get("config") or {}
        routing_enabled = routing_integration.get("enabled", False)
        enc_secrets = await db.get_integration_secret_values(int(routing_integration["id"]))
        routing_token_saved = "webhook_auth_token" in enc_secrets
        if routing_token_saved:
            routing_webhook_auth_token_val = secure_store.decrypt_secret(enc_secrets["webhook_auth_token"]) or "********"
            routing_secrets["webhook_auth_token"] = routing_webhook_auth_token_val
            
    routing_rules_list = routing_config.get("rules") or []
    first_rule = routing_rules_list[0] if (isinstance(routing_rules_list, list) and routing_rules_list) else {}
    routing_forward_all = bool(routing_config.get("forward_all", first_rule.get("forward_all", False)))
    routing_webhook_url = routing_config.get("webhook_url") or first_rule.get("webhook_url") or ""
    raw_phones = routing_config.get("phone_numbers") or first_rule.get("phone_numbers") or []
    if isinstance(raw_phones, list):
        routing_phone_numbers = ", ".join(raw_phones)
    else:
        routing_phone_numbers = str(raw_phones)
    routing_save_history = (
        routing_config.get("save_history")
        if routing_config.get("save_history") is not None
        else first_rule.get("save_history", False)
    )

    attention_integration = await db.get_bot_integration_by_type(bot_id, "attention_policy")
    attention_policy = attention_routing.policy_config(attention_integration) if attention_integration and attention_integration.get("enabled") else None
    attention_default = (attention_policy or {}).get("default_handler") or attention_routing.inferred_default(
        grok_integration, external_agent_integration, routing_integration
    )
    attention_admin_enabled = bool((attention_policy or {}).get("admin_grok_enabled"))
    attention_admin_phones = ", ".join((attention_policy or {}).get("admin_phone_numbers") or [])
    attention_options = "".join(
        f'<option value="{key}" {"selected" if key == attention_default else ""}>{html.escape(label)}</option>'
        for key, label in attention_routing.HANDLERS.items()
    )
    attention_card_html = f"""
        <div class="card" id="attention-policy" style="grid-column:1 / -1;">
          <div class="card-header">
            <h2>Quién atiende WhatsApp</h2>
            <p>Elige quién atiende a los clientes y envía las consultas de tus administradores a Grok Bot. El permiso de campañas se configura por separado.</p>
          </div>
          <p class="muted-text">{"Configuración central activa. Las antiguas opciones de delegación ya no cambian quién atiende." if attention_policy is not None else "Se muestra el responsable actual. Guarda esta configuración para activar la selección central sin cambiar el permiso de campañas."}</p>
          <form method="post" action="/client/bots/{bot_id}/integrations/attention">
            <fieldset style="border:0; padding:0; margin:0; min-width:0;" {"disabled" if session["role"] == "client_viewer" else ""}>
              <label for="attentionDefaultHandler">Responsable predeterminado de atención</label>
              <select id="attentionDefaultHandler" name="default_handler">{attention_options}</select>
              <p class="muted-text">También atenderá las respuestas de clientes a las campañas. Configura y habilita la integración elegida antes de guardar.</p>
              <div class="checkbox-group">
                <input type="checkbox" id="attentionAdminGrok" name="admin_grok_enabled" {"checked" if attention_admin_enabled else ""}>
                <label for="attentionAdminGrok">Enviar administradores a Grok Bot con contexto administrativo</label>
              </div>
              <label for="attentionAdminPhones">Números de administradores de este bot</label>
              <textarea id="attentionAdminPhones" name="admin_phone_numbers" placeholder="Ej. +52 667 123 4567, +52 667 765 4321">{html.escape(attention_admin_phones)}</textarea>
              <p class="muted-text">Incluye el código de país y separa los números con comas o saltos de línea. Esta lista dirige la atención administrativa; no otorga permisos para editar prompts ni controlar otros bots.</p>
              <p class="muted-text">Orden de atención: administradores → reglas específicas por teléfono → responsable predeterminado. La pausa y el relevo humano mantienen el silencio. Si un destino falla, no se cambia automáticamente de agente.</p>
              <button class="btn primary-btn" type="submit">Guardar atención</button>
            </fieldset>
          </form>
        </div>
    """

    # Easybroker integration
    easybroker_integration = await db.get_bot_integration_by_type(bot_id, "easybroker")
    easybroker_config = {}
    easybroker_enabled = False
    easybroker_secrets = {}
    if easybroker_integration:
        easybroker_config = easybroker_integration.get("config") or {}
        easybroker_enabled = easybroker_integration.get("enabled", False)
        enc_secrets = await db.get_integration_secret_values(int(easybroker_integration["id"]))
        if "api_key" in enc_secrets:
            easybroker_secrets["api_key"] = secure_store.decrypt_secret(enc_secrets["api_key"]) or ""
    easybroker_card_html = _render_easybroker_card(
        bot_id=bot_id,
        session=session,
        enabled=easybroker_enabled,
        config_data=easybroker_config,
        secrets=easybroker_secrets,
        csrf_token=csrf_token,
    )

    # Google Drive integration
    google_drive_integration = await db.get_bot_integration_by_type(bot_id, "google_drive")
    google_drive_config = {}
    google_drive_enabled = False
    google_drive_secrets = {}
    if google_drive_integration:
        google_drive_config = google_drive_integration.get("config") or {}
        google_drive_enabled = google_drive_integration.get("enabled", False)
        enc_secrets_gd = await db.get_integration_secret_values(int(google_drive_integration["id"]))
        if "service_account_json" in enc_secrets_gd:
            google_drive_secrets["service_account_json"] = secure_store.decrypt_secret(enc_secrets_gd["service_account_json"]) or ""
    google_drive_card_html = _render_google_drive_card(
        bot_id=bot_id,
        session=session,
        enabled=google_drive_enabled,
        config_data=google_drive_config,
        secrets=google_drive_secrets,
        csrf_token=csrf_token,
    )

    github_integration = await db.get_bot_integration_by_type(bot_id, "github_repository")
    try:
        gateway_cfg = await routing_v2.get_gateway_config(bot_id)
    except Exception:
        gateway_cfg = {
            "enabled": False,
            "webhook_url": "",
            "preset": "grok_bot",
            "allow_campaigns": True,
            "has_reply_api_key": False,
            "has_hmac_secret": False,
            "connection_id": None,
        }
    gateway_flashed_keys = request.session.pop(f"_gateway_keys_{bot_id}", None) or {}
    gateway_base_url = str(getattr(request, "base_url", "") or "").rstrip("/")
    gateway_enabled = bool(gateway_cfg.get("enabled"))
    gateway_webhook_url = str(gateway_cfg.get("webhook_url") or "")
    gateway_preset = str(gateway_cfg.get("preset") or "grok_bot")
    gateway_allow_campaigns = bool(gateway_cfg.get("allow_campaigns", True))
    gateway_keys_html = ""
    if gateway_flashed_keys.get("reply_api_key") or gateway_flashed_keys.get("hmac_secret"):
        rk = html.escape(str(gateway_flashed_keys.get("reply_api_key") or ""))
        hs = html.escape(str(gateway_flashed_keys.get("hmac_secret") or ""))
        gateway_keys_html = f"""
        <div class="card" style="border:1px solid #f59e0b; background:#fffbeb; margin-bottom:20px;">
          <div class="card-header">
            <h2>Credenciales generadas (copia ahora, solo se muestran una vez)</h2>
            <p>Guárdalas en tu bot externo (Grokbot u otra plataforma):</p>
          </div>
          <div style="display:grid; gap:10px; font-size:13px;">
            <div><strong>reply_api_key (Bearer / X-API-Key):</strong><br><code style="word-break:break-all;">{rk}</code></div>
            <div><strong>hmac_secret (X-Asistto-Signature):</strong><br><code style="word-break:break-all;">{hs}</code></div>
          </div>
        </div>"""
    gateway_rotate_btn_html = (
        f'<form method="post" action="/client/bots/{bot_id}/gateway/rotate-keys?csrf_token={html.escape(csrf_token)}" style="margin-top:14px;">'
        f'<button class="btn secondary" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Rotar llaves (reply_api_key y hmac_secret)</button>'
        f"</form>"
        if gateway_cfg.get("connection_id")
        else ""
    )

    github_config = {
        "mode": "humanio_managed",
        "owner": "",
        "repo": "",
        "branch": "main",
        "base_path": "clients/{client_slug}",
        "prompt_path": "prompts/master.md",
        "constitution_path": "docs/pbd/constitucion.md",
        "knowledge_path": "docs/pbd",
        "sync_direction": "panel_to_github",
    }
    github_enabled = True
    github_token_saved = False
    github_token_val = ""
    if github_integration:
        github_config.update(github_integration.get("config") or {})
        github_enabled = bool(github_integration.get("enabled"))
        gh_secrets = await db.get_integration_secret_values(int(github_integration["id"]))
        github_token_val = secure_store.decrypt_secret(gh_secrets.get("github_token") or "") or ""
        github_token_saved = bool(github_token_val)
        
    env_rows_html = ""
    for sec in api_secrets:
        key_name = sec["secret_name"]
        key_safe = html.escape(key_name)
        raw_val = secure_store.decrypt_secret(api_secret_values.get(key_name, "") or "") or ""
        val_safe = html.escape(raw_val)
        env_rows_html += f'''
        <div class="env-var-row" style="display:flex; gap:8px; align-items:center; width:100%;">
          <input name="env_key" placeholder="KEY (Ej. STRIPE_KEY)" value="{key_safe}" style="flex:1; margin:0;" readonly>
          <div class="password-wrapper" style="flex:2;">
            <input type="password" name="env_val" placeholder="Valor del secreto" value="{val_safe}" autocomplete="new-password" style="margin:0;">
            <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
            </button>
          </div>
          <button type="button" class="btn secondary" style="padding:8px 12px; color:var(--red);" onclick="this.parentElement.remove()">X</button>
        </div>
        '''
        
    # Metrics
    metrics = await db.admin_metrics(bot_id=bot_id)
    
    # Recent conversation threads
    recent_threads = await db.list_conversation_threads(limit=5, bot_id=bot_id)
    
    # Fetch Meta templates (skip during background conversation polling to avoid Meta #80008 rate limits)
    templates = []
    templates_error = ""
    req_headers = getattr(request, "headers", None) or {}
    is_background_poll = req_headers.get("X-Asistto-Poll") == "1"
    if not is_background_poll:
        try:
            payload = await meta_provider.list_message_templates(bot_id)
            templates = payload.get("data") or []
        except Exception as exc:
            log.error(f"Error al listar plantillas para bot {bot_id}: {exc}")
            templates_error = str(exc)

    # Fetch Contacts and Campaigns
    search_contacts = search_q.strip() if search_q else None
    tag_filter = tag_q.strip() if tag_q else None
    contacts_limit = 50
    contacts_offset = max(0, cpage - 1) * contacts_limit
    
    contacts = []
    total_contacts = 0
    unique_tags = []
    broadcasts = []
    triggers = []
    
    try:
        contacts = await db.list_contacts(
            bot_id,
            search=search_contacts,
            tag=tag_filter,
            limit=contacts_limit,
            offset=contacts_offset
        )
        total_contacts = await db.count_contacts(bot_id, search=search_contacts, tag=tag_filter)
        unique_tags = await db.list_contact_tags(bot_id)
        broadcasts = await db.list_broadcasts(bot_id, limit=50)
        triggers = await db.list_template_triggers(bot_id, limit=50)
    except Exception as exc:
        log.error(f"Error fetching contacts/broadcasts/triggers state: {exc}")

    # Fetch Conversations and CRM info for client tabs
    await db.qualify_leads_with_action_link(
        config.QUALIFIED_CTA_URL,
        bot_id=bot_id,
    )
    
    threads = await db.list_conversation_threads(limit=100, bot_id=bot_id)
    selected_wa_id = wa_id or (threads[0]["wa_id"] if threads else None)
    messages = await db.list_conversation_messages(selected_wa_id, limit=120, bot_id=bot_id) if selected_wa_id else []
    selected_lead = await db.get_lead(selected_wa_id, bot_id=bot_id) if selected_wa_id else None
    
    # CRM info
    crm_counts = await db.crm_counts(bot_id=bot_id)
    crm_leads = await db.list_leads(
        None if status == "todos" else status,
        limit=200,
        bot_id=bot_id,
    )

    thread_items = "".join(
        f"""
        <a class="chat-item {'active' if selected_wa_id == t['wa_id'] else ''}" href="/client/app?bot_id={bot_id}&tab=conversations&wa_id={html.escape(t["wa_id"])}">
          <div class="chat-item-header">
            <span class="chat-item-name">{html.escape(_display_name(t.get("nombre"), t["wa_id"]))}</span>
            <span class="chat-item-time">{_fmt_dt(t.get("last_message_at")).split(" ")[-1]}</span>
          </div>
          <div class="chat-item-preview">{html.escape(_clip(t.get("last_content"), 60))}</div>
        </a>
        """
        for t in threads
    ) or '<div class="empty" style="padding: 20px; text-align: center; color: var(--muted);">Aún no hay conversaciones.</div>'

    bubble_html = "".join(
        f"""
        <div class="bubble {html.escape(m["role"])}">
          <div class="meta">{html.escape("Bot" if m["role"] == "assistant" else "Cliente")} - {_fmt_dt(m.get("created_at"))}</div>
          <div>{html.escape(m["content"])}</div>
        </div>
        """
        for m in messages
    ) or '<div class="empty" style="padding: 20px; text-align: center; color: var(--muted);">Selecciona una conversación para ver el historial.</div>'

    chat_header = ""
    crm_sidebar = ""
    if selected_wa_id:
        lead_status = (selected_lead or {}).get("qualification_status", "en_progreso")
        name_display = html.escape(_display_name((selected_lead or {}).get("nombre"), selected_wa_id))
        initials = name_display[:2].upper() if name_display else "??"
        
        chat_header = f"""
        <div class="chat-header">
          <div class="chat-avatar">{initials}</div>
          <div class="chat-header-info">
            <strong>{name_display}</strong>
            <small>{html.escape(selected_wa_id)}</small>
          </div>
        </div>
        """
        
        crm_sidebar = f"""
        <div class="chat-crm">
          <div class="crm-section">
            <h3>Detalles del Contacto</h3>
            <div style="font-weight:600;font-size:15px;margin-bottom:4px;">{name_display}</div>
            <div style="color:var(--muted);font-size:13px;margin-bottom:12px;">{html.escape((selected_lead or {}).get("negocio") or "Sin negocio")}</div>
            <a class="btn whatsapp" href="{_wa_link(selected_wa_id)}" target="_blank" style="width:100%; justify-content:center; display:flex; align-items:center; gap:8px; background:#25d366; color:white; border:none; text-decoration:none; border-radius:8px; padding:10px; font-weight:600; font-size:13px;">Conectar por WhatsApp</a>
          </div>
          <div class="crm-section">
            <h3>Estado del Lead</h3>
            <span class="badge b-{html.escape(lead_status)}">{html.escape(lead_status.replace("_", " "))}</span>
          </div>
          <div class="crm-section">
            <h3>Notas</h3>
            <div style="font-size:13px;color:var(--muted);background:#f8fafc;padding:10px;border-radius:8px;border:1px solid var(--line);">
              {html.escape((selected_lead or {}).get("notes") or "Sin notas guardadas.")}
            </div>
          </div>
        </div>
        """

    crm_tabs = [
        ("en_progreso", "No cualificados"),
        ("calificado", "Calificados"),
        ("descalificado", "Descalificados"),
        ("todos", "Todos"),
    ]
    crm_tabs_html = "".join(
        f'<a class="{"active" if key == status else ""}" href="/client/app?bot_id={bot_id}&tab=crm&status={key}">{label} ({sum(crm_counts.values()) if key == "todos" else crm_counts.get(key, 0)})</a>'
        for key, label in crm_tabs
    )
    
    crm_rows = "".join(
        f"""
        <tr>
          <td><strong>{html.escape(_display_name(l.get("nombre"), l["wa_id"]))}</strong><br><span class="muted">{html.escape(l["wa_id"])}</span></td>
          <td>{html.escape(l.get("negocio") or "-")}</td>
          <td><span class="badge b-{html.escape(l["qualification_status"])}">{html.escape(l["qualification_status"].replace("_", " "))}</span><br><span class="muted">{html.escape(l.get("disqualify_reason") or "")}</span></td>
          <td>{_fmt_dt(l.get("updated_at"))}</td>
          <td>
            <div class="actions" style="display:flex; gap:6px;">
              <form class="inline" method="post" action="/client/bots/{bot_id}/crm/{html.escape(l["wa_id"])}/status"><button class="btn secondary" name="status" value="en_progreso" style="padding:6px 10px; font-size:12px; cursor:pointer;">No cualificado</button></form>
              <form class="inline" method="post" action="/client/bots/{bot_id}/crm/{html.escape(l["wa_id"])}/status"><button class="btn primary-btn" name="status" value="calificado" style="padding:6px 10px; font-size:12px; cursor:pointer;">Calificar</button></form>
              <form class="inline" method="post" action="/client/bots/{bot_id}/crm/{html.escape(l["wa_id"])}/status"><button class="btn secondary" name="status" value="descalificado" style="padding:6px 10px; font-size:12px; color:var(--red); cursor:pointer;">Descartar</button></form>
            </div>
          </td>
        </tr>
        """
        for l in crm_leads
    ) or '<tr><td colspan="5" class="empty" style="text-align:center; padding:20px; color:var(--muted);">No hay leads en esta etapa.</td></tr>'

    bot_status = selected_bot.get("status") or "active"
    if bot_status == "active":
        bot_status_class = "success"
        bot_status_label = "Activo"
        bot_dot_color = "#10b981"
        bot_status_title = "Haz clic para PAUSAR el bot (modo humano únicamente)"
    else:
        bot_status_class = "warning"
        bot_status_label = "Pausado"
        bot_dot_color = "#f59e0b"
        bot_status_title = "Haz clic para REANUDAR las respuestas autónomas del bot"

    import base64
    # 2. TEMPLATE PANEL HTML
    templates_rows = ""
    for t in templates:
        t_status = (t.get("status") or "").upper()
        badge_class = "success" if t_status == "APPROVED" else ("danger" if t_status == "REJECTED" else "warning")
        tpl_status_label = "Aprobado" if t_status == "APPROVED" else ("Rechazado" if t_status == "REJECTED" else t.get("status") or "-")
        t_json = json.dumps(t)
        t_b64 = base64.b64encode(t_json.encode("utf-8")).decode("utf-8")
        templates_rows += f"""
        <tr>
          <td style="font-weight:600; font-size:13px;">
            <a href="#" class="template-link" onclick="event.preventDefault(); showTemplateDetailsB64('{t_b64}')" style="text-decoration:none; color:var(--primary); font-weight:600;">{html.escape(t.get("name") or "-")}</a>
            <br><span class="muted-text" style="font-size:11px;">{html.escape(t.get("language") or "-")}</span>
          </td>
          <td><span class="badge" style="font-size:11px;">{html.escape(t.get("category") or "-")}</span></td>
          <td><span class="badge {badge_class}" style="font-size:11px;">{html.escape(tpl_status_label)}</span></td>
        </tr>
        """
        
    if not templates_rows:
        templates_rows = '<tr><td colspan="3" style="text-align:center; padding:20px; color:var(--muted); font-size:13px;">Sin plantillas registradas en Meta para este número.</td></tr>'

    templates_table = f"""
    <div style="overflow-x:auto;">
      <table style="width:100%;">
        <thead>
          <tr>
            <th>Plantilla</th>
            <th>Categoría</th>
            <th>Estado</th>
          </tr>
        </thead>
        <tbody>
          {templates_rows}
        </tbody>
      </table>
    </div>
    """

    templates_error_html = f'<div class="notice-banner error" style="margin-bottom: 15px;">{ICONS["error"]} {html.escape(templates_error)}</div>' if templates_error else ""

    vars_regex = r"/\{\{\s*(\d+)\s*\}\}/g"
    amp_regex = r"/&/g"
    lt_regex = r"/</g"
    gt_regex = r"/>/g"
    bold_regex = r"/\*([^*]+)\*/g"
    italic_regex = r"/_([^_]+)_/g"
    strike_regex = r"/~([^~]+)~/g"
    nl_regex = r"/\n/g"

    templates_panel_html = f"""
    <div id="panel-templates" class="tab-panel">
      {templates_error_html}
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2>Plantillas de Mensajes</h2>
            <p>Lista de plantillas aprobadas por Meta para iniciar conversaciones fuera de la ventana de 24 horas.</p>
          </div>
          {templates_table}
        </div>
        
        <div>
          <div class="card">
            <div class="card-header">
              <h2>Crear Plantilla en Meta</h2>
              <p>Envía una nueva plantilla para revisión y aprobación de Meta.</p>
            </div>
            <form method="post" action="/client/bots/{bot_id}/whatsapp/templates">
              <label>Nombre de la Plantilla</label>
              <input name="name" placeholder="bienvenida_cliente_v1" required style="margin-bottom:12px;" {"readonly" if session["role"] == "client_viewer" else ""}>
              
              <label>Idioma</label>
              <input name="language" value="es_MX" required style="margin-bottom:12px;" {"readonly" if session["role"] == "client_viewer" else ""}>
              
              <label>Categoría</label>
              <select name="category" style="margin-bottom:12px;" {"disabled" if session["role"] == "client_viewer" else ""}>
                <option value="UTILITY">Utility (Servicio, Seguimiento)</option>
                <option value="MARKETING">Marketing (Promociones, Ofertas)</option>
              </select>
              
              <label>Cuerpo de la Plantilla</label>
              <p class="muted-text" style="font-size:12px; margin-top:2px; margin-bottom:6px;">Usa <code>{{{{1}}}}</code>, <code>{{{{2}}}}</code> para agregar variables. Ejemplo: <i>Hola {{{{1}}}}, tu código es {{{{2}}}}</i>.</p>
              <textarea name="body_text" style="min-height: 100px; margin-bottom:12px;" placeholder="Hola {{{{1}}}}, tu cita está agendada para el {{{{2}}}}." required {"readonly" if session["role"] == "client_viewer" else ""}></textarea>
              
              <div id="clientTemplateVarsContainer" style="display:none; margin-bottom:16px;">
                <label style="font-weight:600; display:block; margin-top:12px;">Muestras de Variables</label>
                <p class="muted-text" style="font-size:11px; margin-top:2px; margin-bottom:8px;">Meta requiere un ejemplo real para aprobar cada variable de tu plantilla.</p>
                <div id="clientTemplateVarsInputs" style="display:flex; flex-direction:column; gap:8px;"></div>
              </div>
              
              <div style="margin-top:14px;">
                {"<button class='btn primary-btn' type='submit'>Enviar plantilla</button>" if session["role"] != "client_viewer" else "<span class='badge'>Solo lectura</span>"}
              </div>
            </form>
          </div>
          
          <!-- Live Preview Card -->
          <div class="card" style="margin-top:20px; border:1px solid #bae6fd; background:#f0f9ff; padding:15px; border-radius:8px;">
            <div class="card-header" style="padding-bottom:8px; border-bottom:1px solid #bae6fd; margin-bottom:10px;">
              <h3 style="margin:0; font-size:14px; font-weight:700; color:#0369a1; display:flex; align-items:center; gap:6px;">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:16px; height:16px;"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
                Vista Previa de WhatsApp (Real-time)
              </h3>
            </div>
            <div style="background:#e5ddd5; padding:12px; border-radius:6px; min-height:80px; position:relative; font-family:\'Inter\', sans-serif;">
              <div style="background:#ffffff; padding:8px 10px; border-radius:6px; max-width:90%; font-size:13px; line-height:1.4; color:#000000; box-shadow:0 1px 0.5px rgba(0,0,0,0.13); position:relative;">
                <span id="clientTemplatePreviewBody" style="word-break: break-word;">Escribe el texto de tu plantilla...</span>
                <div style="text-align:right; font-size:10px; color:#a0a0a0; margin-top:4px;">12:00 PM</div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <script>
        (function() {{
          const bodyText = document.querySelector(\'#panel-templates textarea[name="body_text"]\');
          const varsContainer = document.getElementById(\'clientTemplateVarsContainer\');
          const varsInputs = document.getElementById(\'clientTemplateVarsInputs\');
          const previewBody = document.getElementById(\'clientTemplatePreviewBody\');

          function updateTemplatePreview() {{
            let text = bodyText.value || "Escribe el texto de tu plantilla...";
            
            const inputs = varsInputs.querySelectorAll(\'input[name="examples"]\');
            inputs.forEach(input => {{
              const varNum = input.dataset.varNum;
              const val = input.value.trim() || `{{{{${{varNum}}}}}}`;
              text = text.replaceAll(\'{{\' + varNum + \'}}\', val);
            }});

            let formattedText = text
              .replace({amp_regex}, "&amp;")
              .replace({lt_regex}, "&lt;")
              .replace({gt_regex}, "&gt;")
              .replace({bold_regex}, \'<strong>$1</strong>\')
              .replace({italic_regex}, \'<em>$1</em>\')
              .replace({strike_regex}, \'<del>$1</del>\')
              .replace({nl_regex}, \'<br>\');

            previewBody.innerHTML = formattedText;
          }}

          if (bodyText) {{
            function detectVariables() {{
              const text = bodyText.value;
              const regex = {vars_regex};
              let match;
              const detectedVars = new Set();
              while ((match = regex.exec(text)) !== null) {{
                detectedVars.add(parseInt(match[1]));
              }}

              const sortedVars = Array.from(detectedVars).sort((a, b) => a - b);

              const existingValues = {{}};
              varsInputs.querySelectorAll(\'input[name="examples"]\').forEach(input => {{
                existingValues[input.dataset.varNum] = input.value;
              }});

              varsInputs.innerHTML = "";
              if (sortedVars.length > 0) {{
                varsContainer.style.display = "block";
                sortedVars.forEach(varNum => {{
                  const row = document.createElement(\'div\');
                  row.style.cssText = \'display:flex; flex-direction:column; gap:4px; margin-bottom:8px;\';
                  
                  const label = document.createElement(\'label\');
                  label.style.cssText = \'margin:0; font-size:12px; font-weight:600; color:var(--muted);\';
                  label.textContent = `Muestra para {{{{${{varNum}}}}}}`;

                  const input = document.createElement(\'input\');
                  input.type = \'text\';
                  input.name = \'examples\';
                  input.placeholder = `Ej. para {{{{${{varNum}}}}}}`;
                  input.dataset.varNum = varNum;
                  input.required = true;
                  input.value = existingValues[varNum] || "";
                  input.style.margin = \'0\';
                  
                  input.addEventListener(\'input\', updateTemplatePreview);
                  
                  row.appendChild(label);
                  row.appendChild(input);
                  varsInputs.appendChild(row);
                }});
              }} else {{
                varsContainer.style.display = "none";
              }}

              updateTemplatePreview();
            }}

            bodyText.addEventListener(\'input\', detectVariables);
            // Run on load to pick up any prefilled values
            detectVariables();
          }}
        }})();
      </script>
    </div>
    """
    # 2b. CONTACTS PANEL HTML
    contacts_rows = ""
    for c in contacts:
        c_tags = html.escape(c.get("tags") or "")
        tags_badges = "".join(f'<span class="badge" style="margin-right:4px; font-size:10.5px; background:#f1f5f9; color:#475569; border:1px solid #e2e8f0; border-radius:4px; padding:2px 6px;">{t.strip()}</span>' for t in c_tags.split(",") if t.strip())
        contacts_rows += f"""
        <tr>
          <td style="width: 40px; text-align: center;"><input type="checkbox" name="selected_contacts" value="{html.escape(c['wa_id'])}" class="contact-checkbox" onchange="updateSelectedCount()"></td>
          <td style="font-weight:600; font-size:13px; color:var(--ink);">{html.escape(c.get("name") or "-")}</td>
          <td style="font-family:monospace; font-size:12.5px; color:var(--ink);">{html.escape(c.get("wa_id") or "-")}</td>
          <td>{html.escape(c.get("business") or "-")}</td>
          <td>{tags_badges}</td>
          <td style="font-size:11.5px; color:var(--muted);">{_fmt_dt(c.get("created_at"))}</td>
        </tr>
        """
        
    if not contacts_rows:
        contacts_rows = '<tr><td colspan="6" style="text-align:center; padding:30px; color:var(--muted); font-size:13.5px;">No se encontraron contactos en el directorio.</td></tr>'

    tag_options = '<option value="">Todas las etiquetas</option>'
    for t in unique_tags:
        selected_attr = "selected" if t == tag_filter else ""
        tag_options += f'<option value="{html.escape(t)}" {selected_attr}>{html.escape(t)}</option>'

    total_pages = max(1, (total_contacts + contacts_limit - 1) // contacts_limit)
    prev_disabled = "disabled" if cpage <= 1 else ""
    next_disabled = "disabled" if cpage >= total_pages else ""

    # Check if we are in Column Mapping wizard
    if map_file:
        tmp_dir = os.path.join(os.getcwd(), "tmp", "uploads")
        file_path = os.path.join(tmp_dir, map_file)
        headers = extract_headers_from_file(file_path)
        
        if not headers:
            mapping_wizard_html = f"""
            <div class="card" style="margin-top:20px; border:1px solid var(--red); background:#fff1f2;">
              <div class="card-header">
                <h2 style="color:var(--red);">{ICONS["error"]} Error de Lectura</h2>
                <p>No pudimos extraer columnas de tu archivo. Asegúrate de que tenga una fila de encabezados y no esté dañado.</p>
              </div>
              <a href="/client/app?bot_id={bot_id}&tab=contacts" class="btn secondary">Volver al directorio</a>
            </div>
            """
        else:
            def _build_col_select_options(keywords: list[str], required: bool = False) -> str:
                matched_idx = -1
                for idx, h in enumerate(headers):
                    hl = h.lower()
                    if any(kw in hl for kw in keywords):
                        matched_idx = idx
                        break
                opts = []
                if required:
                    placeholder_sel = "selected" if matched_idx < 0 else ""
                    opts.append(f'<option value="" disabled {placeholder_sel}>-- Seleccionar columna --</option>')
                else:
                    none_sel = "selected" if matched_idx < 0 else ""
                    opts.append(f'<option value="-1" {none_sel}>-- No importar (vacío) --</option>')
                for idx, h in enumerate(headers):
                    sel = "selected" if idx == matched_idx else ""
                    opts.append(f'<option value="{idx}" {sel}>{html.escape(h)} (Columna {idx+1})</option>')
                return "".join(opts)

            phone_col_options = _build_col_select_options(["phone", "tel", "cel", "wa", "whatsapp", "móvil", "movil"], required=True)
            name_col_options = _build_col_select_options(["name", "nom", "contacto", "title", "cliente"])
            business_col_options = _build_col_select_options(["busin", "negoc", "empresa", "local", "categoria", "category"])
            tags_col_options = _build_col_select_options(["tag", "etiquet", "score", "clasif"])

            mapping_wizard_html = f"""
            <div class="card" style="margin-top:20px; border:1px solid #bae6fd; background:#f0f9ff;">
              <div class="card-header">
                <h2 style="color:#0369a1;">Mapear Columnas de Importación</h2>
                <p>Asocia las columnas de tu archivo <code>{html.escape(map_file.split(".",1)[-1] or "cargado")}</code> con los atributos de contactos en Asistto.</p>
              </div>
              <form method="post" action="/client/bots/{bot_id}/contacts/import">
                <input type="hidden" name="file_token" value="{html.escape(map_file)}">
                
                <div style="display:flex; flex-direction:column; gap:14px; max-width:500px;">
                  <div>
                    <label style="font-weight:600; margin-bottom:4px;">Columna de Teléfono (Obligatoria)</label>
                    <p class="muted-text" style="font-size:11px; margin:0 0 6px 0;">Debe contener los números telefónicos con prefijo de país.</p>
                    <select name="phone_col" required>
                      {phone_col_options}
                    </select>
                  </div>
                  
                  <div>
                    <label style="font-weight:600; margin-bottom:4px;">Columna de Nombre (Opcional)</label>
                    <select name="name_col">
                      {name_col_options}
                    </select>
                  </div>
                  
                  <div>
                    <label style="font-weight:600; margin-bottom:4px;">Columna de Negocio/Empresa (Opcional)</label>
                    <select name="business_col">
                      {business_col_options}
                    </select>
                  </div>
                  
                  <div>
                    <label style="font-weight:600; margin-bottom:4px;">Columna de Etiquetas (Opcional)</label>
                    <p class="muted-text" style="font-size:11px; margin:0 0 6px 0;">Las etiquetas dentro de la celda deben estar separadas por comas.</p>
                    <select name="tags_col">
                      {tags_col_options}
                    </select>
                  </div>
                </div>
                
                <div style="margin-top:24px; display:flex; gap:10px;">
                  <button class="btn primary-btn" type="submit">Completar Importación</button>
                  <a href="/client/app?bot_id={bot_id}&tab=contacts" class="btn secondary" style="text-decoration:none; display:inline-flex; align-items:center;">Cancelar</a>
                </div>
              </form>
            </div>
            """
        
        contacts_panel_html = f"""
        <div id="panel-contacts" class="tab-panel">
          {mapping_wizard_html}
        </div>
        """
    else:
        contacts_panel_html = f"""
        <div id="panel-contacts" class="tab-panel">
          <div class="grid-contacts" style="display:grid; grid-template-columns:1fr 340px; gap:20px; align-items:start;">
            
            <!-- Left Side: Table -->
            <div class="card">
              <div class="card-header" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
                <div>
                  <h2>Directorio de Contactos</h2>
                  <p>Catálogo de contactos para campañas de difusión por WhatsApp. Total: <strong>{total_contacts}</strong> contactos.</p>
                </div>
              </div>
              
              <!-- Filter & Search Bar -->
              <div style="background:#f8fafc; padding:12px 16px; border-bottom:1px solid var(--line); display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
                <form method="get" action="/client/app" style="display:flex; gap:10px; flex:1; margin:0; flex-wrap:wrap;">
                  <input type="hidden" name="bot_id" value="{bot_id}">
                  <input type="hidden" name="tab" value="contacts">
                  <input name="search_q" placeholder="Buscar por nombre, teléfono..." value="{html.escape(search_q or '')}" style="max-width:240px; margin:0; font-size:13px; padding:6px 10px;">
                  <select name="tag_q" style="max-width:180px; margin:0; font-size:13px; padding:6px 10px;">
                    {tag_options}
                  </select>
                  <button class="btn" type="submit" style="padding:6px 14px; font-size:13px;">Filtrar</button>
                  <a href="/client/app?bot_id={bot_id}&tab=contacts" class="btn secondary" style="text-decoration:none; display:inline-flex; align-items:center; padding:6px 14px; font-size:13px;">Limpiar</a>
                </form>
                
                <div id="contactsActionBar" style="display:none; gap:8px;">
                  <button class="btn" style="background:#2563eb; color:white; border:none; padding:6px 12px; font-size:13px;" onclick="startBroadcastFromSelected()">Crear Difusión ({html.escape("{{count}}")})</button>
                  <form method="post" action="/client/bots/{bot_id}/contacts/delete" id="deleteContactsForm" style="margin:0; padding:0; display:inline;">
                    <input type="hidden" name="selected_contacts_list" id="selectedContactsListInput">
                    <button class="btn secondary" type="button" style="color:var(--red); padding:6px 12px; font-size:13px;" onclick="confirmDeleteContacts()">Eliminar</button>
                  </form>
                </div>
              </div>

              <div style="overflow-x:auto;">
                <table style="width:100%;" id="contactsTable">
                  <thead>
                    <tr>
                      <th style="width: 40px; text-align: center;"><input type="checkbox" id="selectAllContacts" onchange="toggleSelectAllContacts(this)"></th>
                      <th>Nombre</th>
                      <th>Teléfono (WA ID)</th>
                      <th>Negocio</th>
                      <th>Etiquetas</th>
                      <th>Registro</th>
                    </tr>
                  </thead>
                  <tbody>
                    {contacts_rows}
                  </tbody>
                </table>
              </div>
              
              <!-- Paging footer -->
              <div style="padding:14px; border-top:1px solid var(--line); display:flex; justify-content:space-between; align-items:center;">
                <span style="font-size:12.5px; color:var(--muted);">Pág. {cpage} de {total_pages}</span>
                <div style="display:flex; gap:6px;">
                  <a href="/client/app?bot_id={bot_id}&tab=contacts&search_q={html.escape(search_q or '')}&tag_q={html.escape(tag_q or '')}&cpage={cpage - 1}" class="btn secondary {'disabled' if cpage <= 1 else ''}" style="padding:5px 12px; font-size:12px; text-decoration:none;">Anterior</a>
                  <a href="/client/app?bot_id={bot_id}&tab=contacts&search_q={html.escape(search_q or '')}&tag_q={html.escape(tag_q or '')}&cpage={cpage + 1}" class="btn secondary {'disabled' if cpage >= total_pages else ''}" style="padding:5px 12px; font-size:12px; text-decoration:none;">Siguiente</a>
                </div>
              </div>
            </div>
            
            <!-- Right Side: Import & Manual creation -->
            <div style="display:flex; flex-direction:column; gap:20px;">
              <div class="card">
                <div class="card-header">
                  <h2>Importar Contactos</h2>
                  <p>Carga un archivo de Excel (.xlsx) o texto (.csv) con tu lista de contactos para importarlos masivamente.</p>
                </div>
                <form method="post" action="/client/bots/{bot_id}/contacts/upload" enctype="multipart/form-data">
                  <label>Seleccionar Archivo</label>
                  <input type="file" name="file" accept=".csv,.xlsx" required style="font-size:13px; color:var(--muted); margin-bottom:12px;">
                  <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Subir y Mapear</button>
                </form>
              </div>
              
              <div class="card">
                <div class="card-header">
                  <h2>Agregar Contacto Nuevo</h2>
                  <p>Registra un contacto de forma individual en tu directorio.</p>
                </div>
                <form method="post" action="/client/bots/{bot_id}/contacts/create-manual">
                  <label>Nombre Completo</label>
                  <input name="name" placeholder="Ej. Juan Pérez" required style="margin-bottom:10px;" {"readonly" if session["role"] == "client_viewer" else ""}>
                  
                  <label>Teléfono (WhatsApp con prefijo)</label>
                  <input name="wa_id" placeholder="Ej. 5216869032840" required style="margin-bottom:10px;" {"readonly" if session["role"] == "client_viewer" else ""}>
                  
                  <label>Nombre del Negocio</label>
                  <input name="business" placeholder="Ej. Tacos El Pastor" style="margin-bottom:10px;" {"readonly" if session["role"] == "client_viewer" else ""}>
                  
                  <label>Etiquetas (Separadas por coma)</label>
                  <input name="tags" placeholder="Ej. VIP, Prospecto" style="margin-bottom:14px;" {"readonly" if session["role"] == "client_viewer" else ""}>
                  
                  <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Registrar Contacto</button>
                </form>
              </div>
            </div>
            
          </div>
          
          <script>
            function toggleSelectAllContacts(master) {{
              const checkboxes = document.querySelectorAll('.contact-checkbox');
              checkboxes.forEach(cb => cb.checked = master.checked);
              updateSelectedCount();
            }}
            
            function updateSelectedCount() {{
              const selected = document.querySelectorAll('.contact-checkbox:checked');
              const actionBar = document.getElementById('contactsActionBar');
              if (selected.length > 0) {{
                actionBar.style.display = 'flex';
                const btn = actionBar.querySelector('button');
                btn.textContent = `Crear Difusión (${{selected.length}})`;
              }} else {{
                actionBar.style.display = 'none';
              }}
            }}
            
            function startBroadcastFromSelected() {{
              const selected = document.querySelectorAll('.contact-checkbox:checked');
              const ids = Array.from(selected).map(cb => cb.value);
              const url = new URL(window.location.href);
              url.searchParams.set("tab", "campaigns");
              url.searchParams.set("broadcast_selected", ids.join(","));
              window.location.href = url.toString();
            }}
            
            function confirmDeleteContacts() {{
              if (confirm("¿Estás seguro de que deseas eliminar los contactos seleccionados? Esta acción es irreversible.")) {{
                const selected = document.querySelectorAll('.contact-checkbox:checked');
                const ids = Array.from(selected).map(cb => cb.value);
                const form = document.getElementById('deleteContactsForm');
                
                ids.forEach(id => {{
                  const input = document.createElement('input');
                  input.type = 'hidden';
                  input.name = 'selected_contacts';
                  input.value = id;
                  form.appendChild(input);
                }});
                
                form.submit();
              }}
            }}
          </script>
        </div>
        """

    # 2c. CAMPAIGNS PANEL HTML
    broadcast_selected_count = 0
    selected_wa_ids_str = ""
    if broadcast_selected:
        selected_ids_list = [w.strip() for w in broadcast_selected.split(",") if w.strip()]
        broadcast_selected_count = len(selected_ids_list)
    broadcast_selected_count = 0
    selected_wa_ids_str = ""
    if broadcast_selected:
        selected_ids_list = [w.strip() for w in broadcast_selected.split(",") if w.strip()]
        broadcast_selected_count = len(selected_ids_list)
        selected_wa_ids_str = broadcast_selected

    import base64
    broadcast_rows = ""
    for b in broadcasts:
        b_status = b["status"].upper()
        total = b["total_recipients"] or 0
        accepted = b.get("accepted_count") if b.get("accepted_count") is not None else (b.get("sent_count") or 0)
        delivered = b.get("delivered_count") or 0
        read = b.get("read_count") or 0
        failed = b.get("failed_count") or 0
        last_error = (b.get("last_error") or "").strip()
        b_name_b64 = base64.b64encode(b["name"].encode("utf-8")).decode("utf-8")
        
        if b_status == "COMPLETED":
            if failed > 0 and accepted == 0:
                badge_class = "danger"
                b_status_label = "Rechazada / Con fallos"
            elif failed > 0 and accepted > 0:
                badge_class = "warning"
                b_status_label = "Parcialmente enviada"
            else:
                badge_class = "success"
                b_status_label = "Completada"
        elif b_status == "RUNNING":
            badge_class = "warning"
            b_status_label = "Enviando..."
        elif b_status == "FAILED":
            badge_class = "danger"
            b_status_label = "Fallida"
        else:
            badge_class = "info"
            b_status_label = b["status"]
        
        progress_pct = int(min(100, (accepted + failed) * 100 / total)) if total > 0 else 0
        
        scheduled_label = ""
        if b.get("scheduled_at") and b_status == "PENDING":
            scheduled_label = f'<br><small style="color:var(--primary); font-weight:600;">📅 Programada: {_fmt_dt(b.get("scheduled_at"))}</small>'
        
        # Meta error display
        error_html = ""
        if failed > 0 or last_error:
            display_err = last_error or "Error desconocido al procesar plantilla con Meta WhatsApp API"
            err_b64 = base64.b64encode(display_err.encode("utf-8")).decode("utf-8")
            b_tpl_b64 = base64.b64encode(b["template_name"].encode("utf-8")).decode("utf-8")
            error_html = f"""
            <div style="margin-top:6px; background:#fff1f2; border:1px solid #fecdd3; border-radius:5px; padding:6px 8px; font-size:11px; color:#9f1239; line-height:1.35;">
              <div style="display:flex; align-items:flex-start; gap:5px;">
                <span style="font-size:12px; flex-shrink:0;">⚠️</span>
                <div style="flex:1; word-break:break-word;">
                  <strong>Error de Meta:</strong> {html.escape(_clip(display_err, 120))}
                  <button type="button" class="btn" onclick="showCampaignErrorModal('{b["id"]}', '{b_name_b64}', '{b_tpl_b64}', '{err_b64}')" style="background:#fee2e2; border:1px solid #f87171; color:#991b1b; padding:1px 6px; font-size:10.5px; border-radius:4px; font-weight:600; cursor:pointer; margin-top:3px; display:inline-block;">Ver detalle</button>
                </div>
              </div>
            </div>
            """

        metrics_html = f"""
        <div style="display:flex; flex-wrap:wrap; gap:4px; margin-top:5px; font-size:11px;">
          <span class="badge" style="background:#e0f2fe; color:#0369a1; border:1px solid #bae6fd;" title="Aceptados por la API de Meta">🔵 {accepted} aceptados</span>
          <span class="badge" style="background:#dcfce7; color:#15803d; border:1px solid #bbf7d0;" title="Entregados al dispositivo de WhatsApp">🟢 {delivered} entregados</span>
          <span class="badge" style="background:#f3e8ff; color:#7e22ce; border:1px solid #e9d5ff;" title="Leídos por el destinatario">🟣 {read} leídos</span>
          <span class="badge" style="background:#fee2e2; color:#b91c1c; border:1px solid #fecaca;" title="Falló el envío o entrega">🔴 {failed} fallidos</span>
        </div>
        <button type="button" class="btn secondary" onclick="showCampaignRecipientsModal('{b["id"]}', '{b_name_b64}')" style="margin-top:6px; padding:2px 8px; font-size:11px; display:inline-flex; align-items:center; gap:4px; cursor:pointer;">
          <span>📋 Ver destinatarios ({total})</span>
        </button>
        """

        header_badge_html = ""
        if b.get("header_media_url"):
            h_type_label = (b.get("header_type") or "imagen").upper()
            header_badge_html = f'<br><small style="font-size:10.5px; color:#0284c7; font-weight:600; display:inline-flex; align-items:center; gap:3px;">🖼️ Encabezado: {html.escape(h_type_label)}</small>'
        
        broadcast_rows += f"""
        <tr>
          <td style="font-weight:600; font-size:13px; color:var(--ink);">
            {html.escape(b["name"])}
            {header_badge_html}
          </td>
          <td><code>{html.escape(b["template_name"])}</code></td>
          <td style="font-size:12px; min-width:230px;"><strong>{accepted + failed}</strong> / {total} procesados <span class="muted-text">({progress_pct}%)</span><br>
            <div style="width:100%; background:#e2e8f0; height:6px; border-radius:3px; overflow:hidden; margin-top:4px;">
              <div style="width:{progress_pct}%; background:{"var(--red)" if (failed > 0 and accepted == 0) else "var(--primary)"}; height:100%;"></div>
            </div>
            {metrics_html}
            {error_html}
          </td>
          <td><span class="badge {badge_class}" style="font-size:11px;">{html.escape(b_status_label)}</span>{scheduled_label}</td>
          <td style="font-size:11.5px; color:var(--muted);">{_fmt_dt(b.get("created_at"))}</td>
        </tr>
        """
        
    if not broadcast_rows:
        broadcast_rows = '<tr><td colspan="5" style="text-align:center; padding:30px; color:var(--muted); font-size:13.5px;">No se han realizado campañas de difusión.</td></tr>'

    trigger_rows = ""
    for tr in triggers:
        tr_active = tr.get("is_active", True)
        badge_class = "success" if tr_active else "info"
        badge_label = "Activo" if tr_active else "Pausado"
        tr_type = tr.get("trigger_type", "")
        cfg = tr.get("trigger_config") or {}
        if isinstance(cfg, str):
            try:
                cfg = json.loads(cfg)
            except Exception:
                cfg = {}
        if tr_type == "inactivity_hours":
            type_label = f"⏳ Inactividad ({cfg.get('inactivity_hours', 24)}h)"
        elif tr_type == "crm_status_changed":
            type_label = f"🎯 CRM: {cfg.get('crm_status', 'calificado')}"
        elif tr_type == "scheduled_date":
            type_label = f"📅 Fecha ({cfg.get('scheduled_datetime', '')})"
        elif tr_type == "recurring_daily":
            type_label = f"⏰ Diario ({cfg.get('time_of_day', '09:00')})"
        elif tr_type == "recurring_weekly":
            days_str = ", ".join([d.upper() for d in cfg.get("days_of_week", [])])
            type_label = f"🗓️ Semanal ({days_str} - {cfg.get('time_of_day', '09:00')})"
        else:
            type_label = tr_type
        
        total_exec = tr.get("total_executions") or 0
        succ_exec = tr.get("successful_executions") or 0
        last_exec = _fmt_dt(tr.get("last_executed_at")) if tr.get("last_executed_at") else "Nunca"
        
        toggle_btn_text = "Pausar" if tr_active else "Activar"
        toggle_val = "false" if tr_active else "true"
        
        trigger_rows += f"""
        <tr>
          <td style="font-weight:600; font-size:13px; color:var(--ink);">{html.escape(tr["name"])}</td>
          <td><span class="badge" style="background:#f1f5f9; color:#334155; font-size:11.5px;">{html.escape(type_label)}</span></td>
          <td><code>{html.escape(tr["template_name"])}</code></td>
          <td style="font-size:12px;"><strong>{succ_exec}</strong> / {total_exec} envíos<br><small class="muted-text">Último: {last_exec}</small></td>
          <td><span class="badge {badge_class}" style="font-size:11px;">{badge_label}</span></td>
          <td>
            <div style="display:flex; gap:6px; align-items:center;">
              <form method="post" action="/client/bots/{bot_id}/triggers/{tr['id']}/toggle" style="margin:0; padding:0;">
                <input type="hidden" name="is_active" value="{toggle_val}">
                <button class="btn secondary" type="submit" style="padding:4px 8px; font-size:11px;" {"disabled" if session["role"] == "client_viewer" else ""}>{toggle_btn_text}</button>
              </form>
              <form method="post" action="/client/bots/{bot_id}/triggers/{tr['id']}/delete" style="margin:0; padding:0;" onsubmit="return confirm('¿Eliminar disparador?');">
                <button class="btn danger" type="submit" style="padding:4px 8px; font-size:11px;" {"disabled" if session["role"] == "client_viewer" else ""}>Eliminar</button>
              </form>
            </div>
          </td>
        </tr>
        """
        
    if not trigger_rows:
        trigger_rows = '<tr><td colspan="6" style="text-align:center; padding:30px; color:var(--muted); font-size:13.5px;">No hay disparadores automáticos configurados. ¡Crea el primero para automatizar tus plantillas!</td></tr>'

    template_options = '<option value="" disabled selected>-- Seleccionar plantilla --</option>'
    for t in templates:
        if (t.get("status") or "").upper() == "APPROVED":
            template_options += f'<option value="{html.escape(t.get("name"))}">{html.escape(t.get("name"))}</option>'

    templates_json = json.dumps(templates)

    create_view_display = "block" if broadcast_selected else "none"
    list_view_display = "none" if broadcast_selected else "block"

    # Grok Bot Campaigns Banner / Control Box
    if grok_integration and grok_webhook_secret_saved:
        grok_camp_badge_class = "success" if grok_allow_campaigns else "secondary"
        grok_camp_badge_text = "Habilitado para Campañas" if grok_allow_campaigns else "Inactivo para Campañas"
        bot_display_name = (selected_bot.get("name") if selected_bot else None) or "Asistto"
        responder_text = html.escape(attention_routing.HANDLERS.get(attention_default, "Asistto"))
        if attention_admin_enabled:
            responder_text += " · Administradores: Grok Bot"

        
        grok_action_btn = f"""
        <form method="post" action="/client/bots/{bot_id}/campaigns/grok-permission" style="margin:0;">
          <input type="hidden" name="allow_campaigns" value="{'false' if grok_allow_campaigns else 'on'}">
          <button type="submit" class="btn {'secondary' if grok_allow_campaigns else 'primary-btn'}" style="padding:6px 14px; font-size:12px;" {"disabled" if session["role"] == "client_viewer" else ""}>
            {"Desactivar permiso de Grok" if grok_allow_campaigns else "Habilitar permiso para Grok"}
          </button>
        </form>
        """
        grok_campaigns_control_html = f"""
        <div style="margin-bottom:16px; padding:12px 16px; background:var(--bg-card-subtle, #f8fafc); border-radius:8px; border:1px solid var(--border-color, #e2e8f0); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
          <div>
            <div style="display:flex; align-items:center; gap:8px;">
              <strong style="font-size:13px; color:var(--text-main, #0f172a);">🤖 Automatización de Campañas con Grok Bot:</strong>
              <span class="badge {grok_camp_badge_class}">{grok_camp_badge_text}</span>
            </div>
            <p style="margin:4px 0 0 0; font-size:12px; color:var(--muted, #64748b);">
              Permite a Grok Bot disparar campañas de plantillas vía API REST. 
              <strong>Atención de respuestas WhatsApp:</strong> {responder_text}.
            </p>
          </div>
          {grok_action_btn}
        </div>
        """
    else:
        grok_campaigns_control_html = ""

    campaigns_panel_html = f"""
    <div id="panel-campaigns" class="tab-panel">
      
      <!-- Sub-tabs navigation -->
      <div style="display:flex; gap:10px; margin-bottom:20px; border-bottom:1px solid var(--line); padding-bottom:12px;">
        <button id="subtabBtnCampaigns" class="btn primary-btn" onclick="showSubTab('campaigns')" style="display:inline-flex; align-items:center; gap:6px;">
          📣 Campañas Masivas
        </button>
        <button id="subtabBtnTriggers" class="btn secondary" onclick="showSubTab('triggers')" style="display:inline-flex; align-items:center; gap:6px;">
          ⚡ Disparadores Automáticos (Triggers)
        </button>
      </div>

      <!-- ================= SECTION 1: CAMPAIGNS ================= -->
      <div id="subtabContentCampaigns">
        
        <!-- List Campaigns View -->
        <div id="campaignsListView" style="display:{list_view_display};">
          {grok_campaigns_control_html}
          <div class="card">

            <div class="card-header" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
              <div>
                <h2>Campañas de Envío Masivo & Programadas</h2>
                <p>Historial y estado de las campañas de difusión por WhatsApp usando plantillas aprobadas de Meta.</p>
              </div>
              {"<button class='btn primary-btn' onclick='showNewCampaignForm()'>Nueva Campaña</button>" if session["role"] != "client_viewer" else ""}
            </div>
            
            <div style="overflow-x:auto;">
              <table style="width:100%;">
                <thead>
                  <tr>
                    <th>Nombre de Campaña</th>
                    <th>Plantilla Utilizada</th>
                    <th>Progreso de Envío</th>
                    <th>Estado</th>
                    <th>Fecha de Creación</th>
                  </tr>
                </thead>
                <tbody>
                  {broadcast_rows}
                </tbody>
              </table>
            </div>
          </div>
        </div>
        
        <!-- Create Campaign View -->
        <div id="campaignsCreateView" style="display:{create_view_display};">
          <div class="grid-2">
            
            <!-- Left side: Configuration -->
            <div class="card">
              <div class="card-header">
                <h2>Configurar Nueva Campaña</h2>
                <p>Elige tu plantilla, destinatarios y programa el momento del envío.</p>
              </div>
              
              <form method="post" action="/client/bots/{bot_id}/campaigns/create">
                <input type="hidden" name="language_code" id="campaignLangCode" value="es_MX">
                <input type="hidden" name="vars_count" id="campaignVarsCountInput" value="0">
                
                <label>Nombre de la Campaña</label>
                <input name="campaign_name" placeholder="Ej. Promoción Junio 2026" required style="margin-bottom:12px;">
                
                <label>Destinatarios de la Campaña</label>
                <div style="margin-bottom:14px; display:flex; flex-direction:column; gap:8px;">
                  <div style="display:flex; gap:16px;">
                    <label style="display:inline-flex; align-items:center; gap:6px; font-weight:normal; margin:0; cursor:pointer;">
                      <input type="radio" name="recipients_option" value="selected" {"checked" if broadcast_selected else "disabled"} onchange="toggleRecipientsType(this.value)"> 
                      Contactos Seleccionados ({broadcast_selected_count})
                    </label>
                    <label style="display:inline-flex; align-items:center; gap:6px; font-weight:normal; margin:0; cursor:pointer;">
                      <input type="radio" name="recipients_option" value="all" {"" if broadcast_selected else "checked"} onchange="toggleRecipientsType(this.value)"> 
                      Todos los Contactos ({total_contacts})
                    </label>
                  </div>
                  <input type="hidden" name="selected_wa_ids" value="{html.escape(selected_wa_ids_str)}">
                </div>
                
                <label>Momento del Envío</label>
                <div style="margin-bottom:14px; display:flex; flex-direction:column; gap:8px;">
                  <div style="display:flex; gap:16px;">
                    <label style="display:inline-flex; align-items:center; gap:6px; font-weight:normal; margin:0; cursor:pointer;">
                      <input type="radio" name="send_time_option" value="immediate" checked onchange="toggleScheduleInput(this.value)"> 
                      Enviar de inmediato
                    </label>
                    <label style="display:inline-flex; align-items:center; gap:6px; font-weight:normal; margin:0; cursor:pointer;">
                      <input type="radio" name="send_time_option" value="scheduled" onchange="toggleScheduleInput(this.value)"> 
                      Programar fecha y hora
                    </label>
                  </div>
                  <div id="campaignScheduleInputWrapper" style="display:none; margin-top:4px;">
                    <input type="datetime-local" name="scheduled_at" id="campaignScheduledAt" style="margin:0;">
                  </div>
                </div>

                <label>Seleccionar Plantilla Meta</label>
                <select name="template_name" required style="margin-bottom:16px;" onchange="onTemplateSelected(this, 'campaign')">
                  {template_options}
                </select>
                
                <!-- Header Media Container -->
                <div id="campaignHeaderContainer" style="display:none; margin-bottom:18px; background:#f0f9ff; border:1px solid #bae6fd; border-radius:8px; padding:14px;">
                  <label style="font-weight:700; margin-bottom:4px; display:flex; align-items:center; gap:6px; color:#0369a1;">
                    <span>🖼️ Encabezado de la Plantilla (HEADER)</span>
                    <span id="campaignHeaderBadge" class="badge" style="font-size:10px; background:#0284c7; color:#fff;">IMAGEN</span>
                  </label>
                  <p id="campaignHeaderDesc" class="muted-text" style="font-size:12px; margin-top:2px; margin-bottom:10px; color:#0c4a6e;">
                    Esta plantilla requiere una imagen de encabezado para enviarse por WhatsApp. Ingresa la URL pública de la imagen:
                  </p>
                  <input type="url" name="header_media_url" id="campaignHeaderMediaUrl" placeholder="https://ejemplo.com/portada.jpg" style="margin-bottom:6px; background:#fff;" oninput="onHeaderMediaChanged('campaign')">
                  <input type="hidden" name="header_type" id="campaignHeaderType" value="">
                  <small style="font-size:11px; color:#0369a1; display:block;">💡 Tip: Ingresa un enlace público directo a una imagen JPG o PNG. Esta imagen encabezará el mensaje en WhatsApp.</small>
                </div>
                
                <!-- Dynamic Variables Container -->
                <div id="campaignVarsContainer" style="display:none; margin-bottom:20px;">
                  <label style="font-weight:700; margin-bottom:8px; display:block;">Mapear Variables Dinámicas</label>
                  <p class="muted-text" style="font-size:11.5px; margin-top:0; margin-bottom:10px;">Asocia cada marcador <code>{{{{1}}}}</code>, <code>{{{{2}}}}</code> con campos del contacto.</p>
                  <div id="campaignVarsInputs"></div>
                </div>
                <label>Confirmación de envío</label>
                <input name="confirm_send" placeholder="Escribe CONFIRMAR para iniciar" required style="margin-bottom:16px;">
                
                <div style="display:flex; gap:10px;">
                  <button class="btn primary-btn" type="submit">Lanzar Campaña</button>
                  <button class="btn secondary" type="button" onclick="cancelNewCampaign()">Cancelar</button>
                </div>
              </form>
            </div>
            
            <!-- Right side: Template details / Preview -->
            <div class="card" style="border:1px solid #bae6fd; background:#f0f9ff;">
              <div class="card-header" style="border-bottom:1px solid #bae6fd; padding-bottom:8px; margin-bottom:12px;">
                <h3 style="margin:0; font-size:14px; font-weight:700; color:#0369a1; display:flex; align-items:center; gap:6px;">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:16px; height:16px;"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
                  Vista de Plantilla Seleccionada
                </h3>
              </div>
              <div style="background:#e5ddd5; padding:16px; border-radius:6px; min-height:100px; position:relative; font-family:\'Inter\', sans-serif;">
                <div style="background:#ffffff; border-radius:8px; max-width:92%; font-size:13px; line-height:1.4; color:#000000; box-shadow:0 1px 1px rgba(0,0,0,0.13); position:relative; overflow:hidden;">
                  
                  <!-- HEADER preview area -->
                  <div id="campaignPreviewHeader" style="display:none; width:100%; overflow:hidden; border-radius:8px 8px 0 0;"></div>
                  
                  <!-- BODY and TEXT HEADER area -->
                  <div style="padding:10px 12px 6px 12px;">
                    <div id="campaignPreviewHeaderText" style="display:none; font-weight:700; font-size:14px; color:#111827; margin-bottom:6px;"></div>
                    <span id="campaignTemplateText" style="word-break: break-word; color:#333;">Selecciona una plantilla para previsualizar el cuerpo...</span>
                    <div id="campaignPreviewFooter" style="display:none; font-size:11px; color:#667781; margin-top:6px;"></div>
                    <div style="text-align:right; font-size:10px; color:#a0a0a0; margin-top:4px;">12:00 PM</div>
                  </div>
                  
                  <!-- BUTTONS preview area -->
                  <div id="campaignPreviewButtons" style="display:none; border-top:1px solid #f0f2f5;"></div>
                  
                </div>
              </div>
              <div style="margin-top:14px; font-size:12px; color:#0369a1;">
                <strong>Nota:</strong> Los destinatarios recibirán el mensaje con su encabezado y variables correspondientes. Si la variable está mapeada al Nombre, se reemplazará por su nombre real guardado en el directorio.
              </div>
            </div>
            
          </div>
        </div>

      </div>

      <!-- ================= SECTION 2: AUTOMATION TRIGGERS ================= -->
      <div id="subtabContentTriggers" style="display:none;">
        
        <!-- List Triggers View -->
        <div id="triggersListView">
          <div class="card">
            <div class="card-header" style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;">
              <div>
                <h2>Disparadores Automáticos de Plantillas</h2>
                <p>Configura reglas automáticas que disparan plantillas cuando ocurre un evento (ej. inactividad o cambio en CRM).</p>
              </div>
              {"<button class='btn primary-btn' onclick='showNewTriggerForm()'>Nuevo Disparador</button>" if session["role"] != "client_viewer" else ""}
            </div>
            
            <div style="overflow-x:auto;">
              <table style="width:100%;">
                <thead>
                  <tr>
                    <th>Nombre de la Regla</th>
                    <th>Evento / Disparador</th>
                    <th>Plantilla Meta</th>
                    <th>Rendimiento</th>
                    <th>Estado</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {trigger_rows}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <!-- Create Trigger View -->
        <div id="triggersCreateView" style="display:none;">
          <div class="grid-2">
            
            <div class="card">
              <div class="card-header">
                <h2>Crear Nuevo Disparador Automático</h2>
                <p>Define la condición que activará el envío automático de la plantilla.</p>
              </div>
              
              <form method="post" action="/client/bots/{bot_id}/triggers/create">
                <input type="hidden" name="language_code" id="triggerLangCode" value="es_MX">
                <input type="hidden" name="vars_count" id="triggerVarsCountInput" value="0">
                
                <label>Nombre del Disparador</label>
                <input name="trigger_name" placeholder="Ej. Reactivación 24h sin respuesta" required style="margin-bottom:12px;">
                
                <label>Tipo de Evento Disparador</label>
                <select name="trigger_type" id="triggerTypeSelect" required style="margin-bottom:12px;" onchange="onTriggerTypeChange(this.value)">
                  <option value="inactivity_hours">⏳ Inactividad del Usuario (Reactivación fuera de 24h)</option>
                  <option value="crm_status_changed">🎯 Cambio de Estado en CRM de Leads</option>
                  <option value="scheduled_date">📅 Fecha y Hora Específica (Envío Único)</option>
                  <option value="recurring_daily">⏰ Todos los Días (Recurrente Diario)</option>
                  <option value="recurring_weekly">🗓️ Días de la Semana (Recurrente Semanal)</option>
                </select>

                <!-- Inactivity Config -->
                <div id="triggerInactivityConfig" style="margin-bottom:14px;">
                  <label>Horas de Inactividad requeridas</label>
                  <select name="inactivity_hours" style="margin:0;">
                    <option value="12">12 horas sin respuesta</option>
                    <option value="24" selected>24 horas sin respuesta (Cierre de ventana 24h)</option>
                    <option value="48">48 horas sin respuesta (2 días)</option>
                    <option value="72">72 horas sin respuesta (3 días)</option>
                  </select>
                  <small class="muted-text" style="font-size:11px; display:block; margin-top:4px;">Se enviará una sola vez por contacto para evitar saturación.</small>
                </div>

                <!-- CRM Status Config -->
                <div id="triggerCrmConfig" style="display:none; margin-bottom:14px;">
                  <label>Cuando el Lead pase al Estado</label>
                  <select name="crm_status" style="margin:0;">
                    <option value="calificado" selected>Calificado (Interesado / Listo para cita)</option>
                    <option value="descalificado">Descalificado</option>
                    <option value="en_progreso">En Progreso</option>
                  </select>
                </div>

                <!-- Scheduled Date Config -->
                <div id="triggerScheduledDateConfig" style="display:none; margin-bottom:14px;">
                  <label>Fecha y Hora del Envío</label>
                  <input type="datetime-local" name="scheduled_datetime" id="triggerScheduledDatetime" style="margin:0;">
                </div>

                <!-- Recurring Daily Config -->
                <div id="triggerDailyConfig" style="display:none; margin-bottom:14px;">
                  <label>Hora del Envío Diario</label>
                  <input type="time" name="daily_time" value="09:00" style="margin:0;">
                </div>

                <!-- Recurring Weekly Config -->
                <div id="triggerWeeklyConfig" style="display:none; margin-bottom:14px;">
                  <label style="margin-bottom:6px; display:block;">Días de la Semana</label>
                  <div style="display:flex; gap:10px; flex-wrap:wrap; margin-bottom:10px;">
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="mon" checked> Lun</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="tue"> Mar</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="wed"> Mié</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="thu"> Jue</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="fri"> Vie</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="sat"> Sáb</label>
                    <label style="display:inline-flex; align-items:center; gap:4px; font-size:12px; cursor:pointer;"><input type="checkbox" name="weekly_days" value="sun"> Dom</label>
                  </div>
                  <label>Hora del Envío</label>
                  <input type="time" name="weekly_time" value="09:00" style="margin:0;">
                </div>

                <!-- Audience Filter Config -->
                <div id="triggerAudienceConfig" style="display:none; margin-bottom:14px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:12px;">
                  <label style="font-weight:700; margin-bottom:6px; display:block; font-size:12.5px;">🎯 Audiencia Destinataria</label>
                  <select name="audience_type" id="triggerAudienceType" style="margin-bottom:8px;" onchange="onAudienceTypeChange(this.value)">
                    <option value="all" selected>Todos los contactos del bot</option>
                    <option value="tag">Por Etiqueta (Tag)</option>
                    <option value="crm_status">Por Estado de Lead (CRM)</option>
                  </select>
                  <input type="text" name="audience_val" id="triggerAudienceVal" placeholder="Ej: VIP, Promoción, calificado..." style="display:none; margin:0;">
                </div>

                <label>Seleccionar Plantilla Meta</label>
                <select name="template_name" required style="margin-bottom:16px;" onchange="onTemplateSelected(this, 'trigger')">
                  {template_options}
                </select>

                <!-- Header Media Container for Trigger -->
                <div id="triggerHeaderContainer" style="display:none; margin-bottom:18px; background:#f0f9ff; border:1px solid #bae6fd; border-radius:8px; padding:14px;">
                  <label style="font-weight:700; margin-bottom:4px; display:flex; align-items:center; gap:6px; color:#0369a1;">
                    <span>🖼️ Encabezado de la Plantilla (HEADER)</span>
                    <span id="triggerHeaderBadge" class="badge" style="font-size:10px; background:#0284c7; color:#fff;">IMAGEN</span>
                  </label>
                  <p id="triggerHeaderDesc" class="muted-text" style="font-size:12px; margin-top:2px; margin-bottom:10px; color:#0c4a6e;">
                    Esta plantilla requiere una imagen de encabezado para enviarse por WhatsApp. Ingresa la URL pública de la imagen:
                  </p>
                  <input type="url" name="header_media_url" id="triggerHeaderMediaUrl" placeholder="https://ejemplo.com/portada.jpg" style="margin-bottom:6px; background:#fff;" oninput="onHeaderMediaChanged('trigger')">
                  <input type="hidden" name="header_type" id="triggerHeaderType" value="">
                  <small style="font-size:11px; color:#0369a1; display:block;">💡 Tip: Ingresa un enlace directo a una imagen pública (JPG o PNG).</small>
                </div>

                <!-- Dynamic Variables Container for Trigger -->
                <div id="triggerVarsContainer" style="display:none; margin-bottom:20px;">
                  <label style="font-weight:700; margin-bottom:8px; display:block;">Mapear Variables Dinámicas</label>
                  <p class="muted-text" style="font-size:11.5px; margin-top:0; margin-bottom:10px;">Asocia cada marcador <code>{{{{1}}}}</code>, <code>{{{{2}}}}</code> con campos del lead.</p>
                  <div id="triggerVarsInputs"></div>
                </div>

                <div style="display:flex; gap:10px;">
                  <button class="btn primary-btn" type="submit">Guardar y Activar Disparador</button>
                  <button class="btn secondary" type="button" onclick="cancelNewTrigger()">Cancelar</button>
                </div>
              </form>
            </div>

            <!-- Right side: Template preview for trigger -->
            <div class="card" style="border:1px solid #bae6fd; background:#f0f9ff;">
              <div class="card-header" style="border-bottom:1px solid #bae6fd; padding-bottom:8px; margin-bottom:12px;">
                <h3 style="margin:0; font-size:14px; font-weight:700; color:#0369a1; display:flex; align-items:center; gap:6px;">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:16px; height:16px;"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>
                  Vista Previa de Plantilla
                </h3>
              </div>
              <div style="background:#e5ddd5; padding:16px; border-radius:6px; min-height:100px; position:relative; font-family:\'Inter\', sans-serif;">
                <div style="background:#ffffff; border-radius:8px; max-width:92%; font-size:13px; line-height:1.4; color:#000000; box-shadow:0 1px 1px rgba(0,0,0,0.13); position:relative; overflow:hidden;">
                  
                  <!-- HEADER preview area -->
                  <div id="triggerPreviewHeader" style="display:none; width:100%; overflow:hidden; border-radius:8px 8px 0 0;"></div>
                  
                  <!-- BODY and TEXT HEADER area -->
                  <div style="padding:10px 12px 6px 12px;">
                    <div id="triggerPreviewHeaderText" style="display:none; font-weight:700; font-size:14px; color:#111827; margin-bottom:6px;"></div>
                    <span id="triggerTemplateText" style="word-break: break-word; color:#333;">Selecciona una plantilla para previsualizar el cuerpo...</span>
                    <div id="triggerPreviewFooter" style="display:none; font-size:11px; color:#667781; margin-top:6px;"></div>
                    <div style="text-align:right; font-size:10px; color:#a0a0a0; margin-top:4px;">12:00 PM</div>
                  </div>
                  
                  <!-- BUTTONS preview area -->
                  <div id="triggerPreviewButtons" style="display:none; border-top:1px solid #f0f2f5;"></div>
                  
                </div>
              </div>
              <div style="margin-top:14px; font-size:12px; color:#0369a1;">
                <strong>Funcionamiento:</strong> El sistema evaluará continuamente esta regla en segundo plano y despachará la plantilla oficial a través de WhatsApp Cloud API automáticamente.
              </div>
            </div>

          </div>
        </div>

      </div>
      
      <script>
        const metaTemplates = {templates_json};
        
        function showSubTab(tab) {{
          const btnCamp = document.getElementById('subtabBtnCampaigns');
          const btnTrig = document.getElementById('subtabBtnTriggers');
          const contentCamp = document.getElementById('subtabContentCampaigns');
          const contentTrig = document.getElementById('subtabContentTriggers');
          
          if (tab === 'triggers') {{
            btnCamp.className = 'btn secondary';
            btnTrig.className = 'btn primary-btn';
            contentCamp.style.display = 'none';
            contentTrig.style.display = 'block';
          }} else {{
            btnCamp.className = 'btn primary-btn';
            btnTrig.className = 'btn secondary';
            contentCamp.style.display = 'block';
            contentTrig.style.display = 'none';
          }}
        }}

        // Check URL params for subtab
        (function() {{
          const urlParams = new URLSearchParams(window.location.search);
          if (urlParams.get('subtab') === 'triggers') {{
            showSubTab('triggers');
          }}
        }})();

        function showNewCampaignForm() {{
          document.getElementById('campaignsListView').style.display = 'none';
          document.getElementById('campaignsCreateView').style.display = 'block';
        }}
        
        function cancelNewCampaign() {{
          document.getElementById('campaignsListView').style.display = 'block';
          document.getElementById('campaignsCreateView').style.display = 'none';
          const url = new URL(window.location.href);
          if (url.searchParams.has("broadcast_selected")) {{
            url.searchParams.delete("broadcast_selected");
            window.location.href = url.toString();
          }}
        }}

        function showNewTriggerForm() {{
          document.getElementById('triggersListView').style.display = 'none';
          document.getElementById('triggersCreateView').style.display = 'block';
        }}

        function cancelNewTrigger() {{
          document.getElementById('triggersListView').style.display = 'block';
          document.getElementById('triggersCreateView').style.display = 'none';
        }}

        function toggleScheduleInput(val) {{
          const wrapper = document.getElementById('campaignScheduleInputWrapper');
          const input = document.getElementById('campaignScheduledAt');
          if (val === 'scheduled') {{
            wrapper.style.display = 'block';
            input.required = true;
          }} else {{
            wrapper.style.display = 'none';
            input.required = false;
          }}
        }}

        function onTriggerTypeChange(type) {{
          const inact = document.getElementById('triggerInactivityConfig');
          const crm = document.getElementById('triggerCrmConfig');
          const schDate = document.getElementById('triggerScheduledDateConfig');
          const daily = document.getElementById('triggerDailyConfig');
          const weekly = document.getElementById('triggerWeeklyConfig');
          const aud = document.getElementById('triggerAudienceConfig');
          
          if (inact) inact.style.display = type === 'inactivity_hours' ? 'block' : 'none';
          if (crm) crm.style.display = type === 'crm_status_changed' ? 'block' : 'none';
          if (schDate) schDate.style.display = type === 'scheduled_date' ? 'block' : 'none';
          if (daily) daily.style.display = type === 'recurring_daily' ? 'block' : 'none';
          if (weekly) weekly.style.display = type === 'recurring_weekly' ? 'block' : 'none';
          
          if (aud) {{
            aud.style.display = (type === 'scheduled_date' || type === 'recurring_daily' || type === 'recurring_weekly') ? 'block' : 'none';
          }}
        }}

        function onAudienceTypeChange(val) {{
          const audInput = document.getElementById('triggerAudienceVal');
          if (!audInput) return;
          if (val === 'tag') {{
            audInput.style.display = 'block';
            audInput.placeholder = 'Nombre de la etiqueta (Ej: VIP, Promo)';
            audInput.required = true;
          }} else if (val === 'crm_status') {{
            audInput.style.display = 'block';
            audInput.placeholder = 'Estado en CRM (calificado, descalificado, en_progreso)';
            audInput.required = true;
          }} else {{
            audInput.style.display = 'none';
            audInput.required = false;
          }}
        }}
        
        function toggleRecipientsType(val) {{
          // logic placeholder
        }}
        
        function onTemplateSelected(select, targetPrefix) {{
          const templateName = select.value;
          const selectedTpl = metaTemplates.find(t => t.name === templateName);
          const prefix = targetPrefix === 'trigger' ? 'trigger' : 'campaign';
          
          const variablesContainer = document.getElementById(`${{prefix}}VarsContainer`);
          const variablesInputs = document.getElementById(`${{prefix}}VarsInputs`);
          const previewText = document.getElementById(`${{prefix}}TemplateText`);
          const langCodeInput = document.getElementById(`${{prefix}}LangCode`);
          const varsCountInput = document.getElementById(`${{prefix}}VarsCountInput`);

          // Header Media elements
          const headerContainer = document.getElementById(`${{prefix}}HeaderContainer`);
          const headerBadge = document.getElementById(`${{prefix}}HeaderBadge`);
          const headerDesc = document.getElementById(`${{prefix}}HeaderDesc`);
          const headerMediaUrlInput = document.getElementById(`${{prefix}}HeaderMediaUrl`);
          const headerTypeInput = document.getElementById(`${{prefix}}HeaderType`);
          const previewHeader = document.getElementById(`${{prefix}}PreviewHeader`);
          const previewHeaderText = document.getElementById(`${{prefix}}PreviewHeaderText`);
          const previewFooter = document.getElementById(`${{prefix}}PreviewFooter`);
          const previewButtons = document.getElementById(`${{prefix}}PreviewButtons`);
          
          if (!selectedTpl) return;
          
          if (langCodeInput) {{
            langCodeInput.value = selectedTpl.language || "es_MX";
          }}

          // 1. HEADER COMPONENT HANDLING
          const comps = selectedTpl.components || [];
          const headerComp = comps.find(c => (c.type || '').toUpperCase() === 'HEADER');

          if (headerComp) {{
            const format = (headerComp.format || 'TEXT').toUpperCase();
            if (headerTypeInput) headerTypeInput.value = format.toLowerCase();

            if (format === 'IMAGE') {{
              if (headerContainer) headerContainer.style.display = 'block';
              if (headerBadge) {{ headerBadge.innerText = 'IMAGEN'; headerBadge.className = 'badge'; headerBadge.style.cssText = 'font-size:10px; background:#0284c7; color:#fff;'; }}
              if (headerDesc) headerDesc.innerText = 'Esta plantilla requiere una imagen de encabezado (HEADER) para enviarse por WhatsApp. Ingresa la URL pública de la imagen:';
              if (headerMediaUrlInput) {{
                headerMediaUrlInput.required = true;
                if (headerComp.example && headerComp.example.header_url && headerComp.example.header_url[0]) {{
                  headerMediaUrlInput.value = headerComp.example.header_url[0];
                }}
              }}
              if (previewHeader) {{
                previewHeader.style.display = 'block';
                const curVal = headerMediaUrlInput ? headerMediaUrlInput.value.trim() : '';
                if (curVal) {{
                  previewHeader.innerHTML = `<img src="${{curVal}}" style="width:100%; max-height:220px; object-fit:cover; display:block;" onerror="this.parentElement.innerHTML='<div style=\\\'background:#fee2e2; color:#991b1b; padding:12px; font-size:11.5px; text-align:center;\\\'>⚠️ No se pudo cargar la imagen desde la URL.</div>'">`;
                }} else {{
                  previewHeader.innerHTML = `
                    <div style="background:#f1f5f9; border-bottom:1px dashed #cbd5e1; padding:22px 14px; text-align:center; color:#64748b; font-size:12px; display:flex; flex-direction:column; align-items:center; gap:6px;">
                      <svg style="width:28px; height:28px; color:#94a3b8;" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"/></svg>
                      <strong>[ Imagen de encabezado requerida ]</strong>
                      <span style="font-size:11px; color:#94a3b8;">Ingresa la URL en el formulario de la izquierda</span>
                    </div>
                  `;
                }}
              }}
              if (previewHeaderText) previewHeaderText.style.display = 'none';
            }} else if (format === 'VIDEO' || format === 'DOCUMENT') {{
              if (headerContainer) headerContainer.style.display = 'block';
              if (headerBadge) {{ headerBadge.innerText = format; headerBadge.className = 'badge'; headerBadge.style.cssText = 'font-size:10px; background:#0284c7; color:#fff;'; }}
              if (headerDesc) headerDesc.innerText = `Esta plantilla requiere un archivo multimedia (${{format}}) de encabezado para enviarse. Ingresa la URL pública:`;
              if (headerMediaUrlInput) headerMediaUrlInput.required = true;
              if (previewHeader) {{
                previewHeader.style.display = 'block';
                const icon = format === 'VIDEO' ? '🎥' : '📄';
                previewHeader.innerHTML = `<div style="background:#f8fafc; border-bottom:1px solid #e2e8f0; padding:16px; text-align:center; font-size:12px; font-weight:600; color:#475569;">${{icon}} [ Encabezado: ${{format}} ]</div>`;
              }}
              if (previewHeaderText) previewHeaderText.style.display = 'none';
            }} else if (format === 'TEXT') {{
              if (headerContainer) headerContainer.style.display = 'none';
              if (headerMediaUrlInput) {{ headerMediaUrlInput.required = false; headerMediaUrlInput.value = ''; }}
              if (previewHeader) {{ previewHeader.style.display = 'none'; previewHeader.innerHTML = ''; }}
              if (previewHeaderText) {{
                previewHeaderText.style.display = 'block';
                previewHeaderText.innerText = headerComp.text || '';
              }}
            }}
          }} else {{
            if (headerContainer) headerContainer.style.display = 'none';
            if (headerMediaUrlInput) {{ headerMediaUrlInput.required = false; headerMediaUrlInput.value = ''; }}
            if (headerTypeInput) headerTypeInput.value = '';
            if (previewHeader) {{ previewHeader.style.display = 'none'; previewHeader.innerHTML = ''; }}
            if (previewHeaderText) previewHeaderText.style.display = 'none';
          }}
          
          // 2. BODY COMPONENT HANDLING
          const bodyComp = comps.find(c => (c.type || '').toUpperCase() === 'BODY');
          const bodyText = bodyComp ? bodyComp.text : "";
          if (previewText) {{
            previewText.innerHTML = bodyText.replace(/\\n/g, '<br>');
          }}

          // 3. FOOTER COMPONENT HANDLING
          const footerComp = comps.find(c => (c.type || '').toUpperCase() === 'FOOTER');
          if (previewFooter) {{
            if (footerComp && footerComp.text) {{
              previewFooter.style.display = 'block';
              previewFooter.innerText = footerComp.text;
            }} else {{
              previewFooter.style.display = 'none';
              previewFooter.innerText = '';
            }}
          }}

          // 4. BUTTONS COMPONENT HANDLING
          const buttonsComp = comps.find(c => (c.type || '').toUpperCase() === 'BUTTONS');
          if (previewButtons) {{
            if (buttonsComp && buttonsComp.buttons && buttonsComp.buttons.length > 0) {{
              previewButtons.style.display = 'block';
              previewButtons.innerHTML = buttonsComp.buttons.map(btn => {{
                const icon = btn.type === 'PHONE_NUMBER' ? '📞' : (btn.type === 'QUICK_REPLY' ? '💬' : '🔗');
                return `<div style="padding:8px 12px; text-align:center; color:#0284c7; font-weight:600; font-size:12.5px; border-top:1px solid #f1f5f9; display:flex; align-items:center; justify-content:center; gap:6px;">
                  <span>${{icon}}</span>
                  <span>${{btn.text || 'Botón'}}</span>
                </div>`;
              }}).join('');
            }} else {{
              previewButtons.style.display = 'none';
              previewButtons.innerHTML = '';
            }}
          }}
          
          // 5. BODY DYNAMIC VARIABLES
          const regex = /\\{{\\s*(\\d+)\\s*\\}}/g;
          let match;
          const vars = new Set();
          while ((match = regex.exec(bodyText)) !== null) {{
            vars.add(parseInt(match[1]));
          }}
          
          const sortedVars = Array.from(vars).sort((a, b) => a - b);
          if (varsCountInput) {{
            varsCountInput.value = sortedVars.length;
          }}
          
          variablesInputs.innerHTML = "";
          if (sortedVars.length > 0) {{
            variablesContainer.style.display = "block";
            sortedVars.forEach(varNum => {{
              const div = document.createElement('div');
              div.style.cssText = 'background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:12px; margin-bottom:12px;';
              div.innerHTML = `
                <label style="font-weight:600; margin-bottom:4px; display:block; font-size:12.5px;">Variable {{{{${{varNum}}}}}}</label>
                <div style="display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
                  <select name="var_map_type_${{varNum}}" style="margin:0; flex:1; max-width:200px;" onchange="toggleVarValueInput('${{prefix}}', ${{varNum}}, this.value)">
                    <option value="name">Nombre del Contacto</option>
                    <option value="business">Negocio del Contacto</option>
                    <option value="wa_id">Teléfono del Contacto</option>
                    <option value="fixed">Valor Fijo (Texto estático)</option>
                  </select>
                  <input type="text" name="var_map_value_${{varNum}}" id="${{prefix}}_var_map_value_input_${{varNum}}" placeholder="Ej. Clinica Dental" style="display:none; margin:0; flex:2;" required disabled>
                </div>
              `;
              variablesInputs.appendChild(div);
            }});
          }} else {{
            variablesContainer.style.display = "none";
          }}
        }}

        function onHeaderMediaChanged(prefix) {{
          const input = document.getElementById(`${{prefix}}HeaderMediaUrl`);
          const previewHeader = document.getElementById(`${{prefix}}PreviewHeader`);
          if (!input || !previewHeader) return;
          const url = input.value.trim();
          if (url) {{
            previewHeader.style.display = 'block';
            previewHeader.innerHTML = `<img src="${{url}}" style="width:100%; max-height:220px; object-fit:cover; display:block;" onerror="this.parentElement.innerHTML='<div style=\\\'background:#fee2e2; color:#991b1b; padding:12px; font-size:11.5px; text-align:center;\\\'>⚠️ No se pudo cargar la imagen desde la URL.</div>'">`;
          }}
        }}
        
        function toggleVarValueInput(prefix, varNum, val) {{
          const input = document.getElementById(`${{prefix}}_var_map_value_input_${{varNum}}`);
          if (!input) return;
          if (val === 'fixed') {{
            input.style.display = 'block';
            input.required = true;
            input.disabled = false;
          }} else {{
            input.style.display = 'none';
            input.required = false;
            input.disabled = true;
          }}
        }}
      </script>

      <!-- Modal para ver detalle de la plantilla -->
      <div id="templateDetailsModal" class="modal-overlay" onclick="closeTemplateDetailsModal(event)">
        <div class="modal-content" onclick="event.stopPropagation()">
          <div class="modal-header">
            <h3 id="modalTemplateName">Detalles de la Plantilla</h3>
            <button class="modal-close-btn" onclick="closeTemplateDetailsModal(event)">&times;</button>
          </div>
          <div class="modal-body" style="max-height: 70vh; overflow-y: auto;">
            <div style="display:grid; grid-template-columns: 1fr 1fr; gap:16px; margin-bottom: 20px;">
              <div>
                <span class="muted-text" style="font-size:11px; display:block; text-transform:uppercase; font-weight:600; color:var(--muted);">Idioma</span>
                <strong id="modalTemplateLang" style="font-size:14px; color:var(--ink);">-</strong>
              </div>
              <div>
                <span class="muted-text" style="font-size:11px; display:block; text-transform:uppercase; font-weight:600; color:var(--muted);">Categoría</span>
                <span id="modalTemplateCat" class="badge" style="font-size:11px; margin-top:2px;">-</span>
              </div>
              <div>
                <span class="muted-text" style="font-size:11px; display:block; text-transform:uppercase; font-weight:600; color:var(--muted);">Estado en Meta</span>
                <span id="modalTemplateStatus" class="badge" style="font-size:11px; margin-top:2px;">-</span>
              </div>
            </div>
            
            <div style="border: 1px solid var(--line); border-radius: 8px; padding: 16px; background:#f8fafc; margin-bottom: 20px;">
              <span class="muted-text" style="font-size:11px; display:block; text-transform:uppercase; font-weight:600; margin-bottom:8px; color:var(--muted);">Estructura de la Plantilla</span>
              <div id="modalTemplatePreview" style="font-size:13px; line-height:1.5; color:var(--ink);">
                Estructura de la plantilla...
              </div>
            </div>
            
            <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 8px; padding: 12px 16px; display: flex; gap: 10px; align-items: flex-start;">
              <svg viewBox="0 0 24 24" fill="none" stroke="#d97706" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 20px; height: 20px; flex-shrink:0; margin-top: 2px;">
                <circle cx="12" cy="12" r="10"></circle>
                <line x1="12" y1="16" x2="12" y2="12"></line>
                <line x1="12" y1="8" x2="12.01" y2="8"></line>
              </svg>
              <div style="font-size: 12px; color: #92400e; line-height: 1.4;">
                <strong>Nota sobre la edición:</strong> De acuerdo con las políticas de Meta, las plantillas aprobadas no se pueden modificar directamente para no interrumpir campañas activas. Si necesitas cambios, crea una nueva plantilla (ej. con sufijo <code>_v2</code>).
              </div>
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn secondary" onclick="closeTemplateDetailsModal(event)" style="padding: 6px 14px; font-size:13px;">Cerrar</button>
          </div>
        </div>
      </div>

      <!-- Modal para ver error de campaña devuelto por Meta -->
      <div id="campaignErrorModal" class="modal-overlay" onclick="closeCampaignErrorModal(event)">
        <div class="modal-content" onclick="event.stopPropagation()" style="max-width:560px;">
          <div class="modal-header" style="background:#fff1f2; border-bottom:1px solid #fecdd3;">
            <h3 id="modalCampaignErrTitle" style="color:#9f1239; margin:0; font-size:16px; display:flex; align-items:center; gap:8px;">
              <span>⚠️</span> Detalle del Error de Meta WhatsApp API
            </h3>
            <button class="modal-close-btn" onclick="closeCampaignErrorModal(event)">&times;</button>
          </div>
          <div class="modal-body" style="max-height: 70vh; overflow-y: auto; padding:20px;">
            <div style="display:grid; grid-template-columns: 1fr 1fr; gap:12px; margin-bottom: 16px;">
              <div>
                <span class="muted-text" style="font-size:11px; text-transform:uppercase; font-weight:700; color:var(--muted); display:block;">Campaña</span>
                <strong id="modalCampaignErrName" style="font-size:13px; color:var(--ink);">-</strong>
              </div>
              <div>
                <span class="muted-text" style="font-size:11px; text-transform:uppercase; font-weight:700; color:var(--muted); display:block;">Plantilla Meta</span>
                <code id="modalCampaignErrTpl" style="font-size:12px;">-</code>
              </div>
            </div>
            
            <div style="margin-bottom:16px;">
              <span class="muted-text" style="font-size:11px; text-transform:uppercase; font-weight:700; color:var(--muted); display:block; margin-bottom:6px;">Mensaje de Error devuelto por Meta</span>
              <div id="modalCampaignErrRaw" style="background:#0f172a; color:#f87171; padding:12px 14px; border-radius:6px; font-family:monospace; font-size:12px; line-height:1.5; white-space:pre-wrap; word-break:break-word; max-height:180px; overflow-y:auto; border:1px solid #334155;">-</div>
            </div>

            <div id="modalCampaignErrHelp" style="background:#eff6ff; border:1px solid #bfdbfe; border-radius:6px; padding:14px; font-size:12.5px; line-height:1.5;">
              <!-- Guía de resolución inyectada dinámicamente -->
            </div>
          </div>
          <div class="modal-footer" style="padding:12px 20px;">
            <button class="btn secondary" onclick="closeCampaignErrorModal(event)" style="padding: 6px 16px; font-size:13px;">Cerrar</button>
          </div>
        </div>
      </div>

      <!-- Modal para ver destinatarios y status de entrega de Meta -->
      <div id="campaignRecipientsModal" class="modal-overlay" onclick="closeCampaignRecipientsModal(event)">
        <div class="modal-content" onclick="event.stopPropagation()" style="max-width:880px; width:95%;">
          <div class="modal-header" style="background:#f8fafc; border-bottom:1px solid #e2e8f0;">
            <div>
              <h3 id="modalCampaignRecipientsTitle" style="color:var(--ink); margin:0; font-size:16px; display:flex; align-items:center; gap:8px;">
                <span>📊</span> Estado de Entrega por Destinatario
              </h3>
              <small id="modalCampaignRecipientsSub" style="color:var(--muted); font-size:12px; display:block; margin-top:2px;">Campaña: -</small>
            </div>
            <button class="modal-close-btn" onclick="closeCampaignRecipientsModal(event)">&times;</button>
          </div>
          <div class="modal-body" style="max-height: 70vh; overflow-y: auto; padding:16px 20px;">
            <div id="modalCampaignRecipientsCounts" style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:16px; padding:10px 14px; background:#f1f5f9; border-radius:6px;">
              <!-- Badges de resumen dinámicos -->
            </div>

            <div style="overflow-x:auto;">
              <table style="width:100%; font-size:12px; border-collapse:collapse;" id="modalCampaignRecipientsTable">
                <thead>
                  <tr style="border-bottom:2px solid #e2e8f0; text-align:left; color:var(--muted); font-size:11px; text-transform:uppercase;">
                    <th style="padding:8px 6px;">Destinatario</th>
                    <th style="padding:8px 6px;">Estado Meta</th>
                    <th style="padding:8px 6px;">WAMID (ID Meta)</th>
                    <th style="padding:8px 6px;">Fechas</th>
                    <th style="padding:8px 6px;">Error / Detalle Meta</th>
                  </tr>
                </thead>
                <tbody id="modalCampaignRecipientsBody">
                  <tr><td colspan="5" style="text-align:center; padding:20px; color:var(--muted);">Cargando destinatarios...</td></tr>
                </tbody>
              </table>
            </div>
          </div>
          <div class="modal-footer" style="padding:12px 20px;">
            <button class="btn secondary" onclick="closeCampaignRecipientsModal(event)" style="padding: 6px 16px; font-size:13px;">Cerrar</button>
          </div>
        </div>
      </div>

      <script>
        function showCampaignErrorModal(id, nameB64, tplB64, errB64) {{
          try {{
            const name = atob(nameB64);
            const tpl = atob(tplB64);
            const err = atob(errB64);
            document.getElementById('modalCampaignErrName').innerText = name;
            document.getElementById('modalCampaignErrTpl').innerText = tpl;
            document.getElementById('modalCampaignErrRaw').innerText = err;
            
            const helpEl = document.getElementById('modalCampaignErrHelp');
            const lowerErr = err.toLowerCase();
            
            if (lowerErr.includes('expected image') || (lowerErr.includes('image') && lowerErr.includes('header')) || lowerErr.includes("param template['components']")) {{
              helpEl.style.background = '#eff6ff';
              helpEl.style.borderColor = '#bfdbfe';
              helpEl.style.color = '#1e40af';
              helpEl.innerHTML = `
                <div style="font-weight:700; margin-bottom:4px; font-size:13px;">💡 Diagnóstico y Solución: Encabezado de Imagen (HEADER)</div>
                Esta plantilla (<code>${{tpl}}</code>) fue creada en Meta con un <strong>encabezado multimedia de IMAGEN</strong>.<br><br>
                Al crear la campaña en Asistto, debes completar el campo <strong>"Encabezado de la Plantilla (HEADER)"</strong> con la URL pública directa de la imagen (JPG/PNG). Si no se proporciona la URL de la imagen, Meta rechaza automáticamente el envío.
              `;
            }} else if (lowerErr.includes('oauthexception') || lowerErr.includes('token') || lowerErr.includes('190')) {{
              helpEl.style.background = '#fefce8';
              helpEl.style.borderColor = '#fef08a';
              helpEl.style.color = '#854d0e';
              helpEl.innerHTML = `
                <div style="font-weight:700; margin-bottom:4px; font-size:13px;">💡 Diagnóstico y Solución: Token de Meta Expirado</div>
                El token de acceso a la API de WhatsApp Cloud caducó o no cuenta con los permisos necesarios. Dirígete a la pestaña <strong>Conectar WhatsApp</strong> para refrescar la autenticación.
              `;
            }} else if (lowerErr.includes('131026') || lowerErr.includes('undeliverable') || lowerErr.includes('payment')) {{
              helpEl.style.background = '#fefce8';
              helpEl.style.borderColor = '#fef08a';
              helpEl.style.color = '#854d0e';
              helpEl.innerHTML = `
                <div style="font-weight:700; margin-bottom:4px; font-size:13px;">💡 Diagnóstico y Solución: Entrega de Mensaje o Facturación</div>
                Meta no pudo entregar el mensaje o la cuenta de WhatsApp Business requiere verificar el método de pago en el Administrador Comercial de Meta (Business Manager).
              `;
            }} else {{
              helpEl.style.background = '#f8fafc';
              helpEl.style.borderColor = '#e2e8f0';
              helpEl.style.color = '#334155';
              helpEl.innerHTML = `
                <div style="font-weight:700; margin-bottom:4px; font-size:13px;">💡 Diagnóstico de Meta API</div>
                Meta reportó el fallo detallado arriba. Verifica los parámetros mapeados y que los números destinatarios sean cuentas activas de WhatsApp.
              `;
            }}
            
            const modal = document.getElementById('campaignErrorModal');
            if (modal) modal.classList.add('active');
          }} catch(e) {{
            console.error(e);
            alert('Error al desplegar detalle del error: ' + e);
          }}
        }}

        function closeCampaignErrorModal(event) {{
          if (event) event.preventDefault();
          const modal = document.getElementById('campaignErrorModal');
          if (modal) modal.classList.remove('active');
        }}

        async function showCampaignRecipientsModal(campaignId, nameB64) {{
          try {{
            const name = nameB64 ? atob(nameB64) : `Campaña #${{campaignId}}`;
            document.getElementById('modalCampaignRecipientsSub').innerText = `Campaña: ${{name}} (ID: #${{campaignId}})`;
            const countsEl = document.getElementById('modalCampaignRecipientsCounts');
            const tbody = document.getElementById('modalCampaignRecipientsBody');
            countsEl.innerHTML = '<span class="muted-text">Cargando métricas de entrega...</span>';
            tbody.innerHTML = '<tr><td colspan="5" style="text-align:center; padding:20px; color:var(--muted);">Cargando lista de destinatarios...</td></tr>';
            
            const modal = document.getElementById('campaignRecipientsModal');
            if (modal) modal.classList.add('active');

            const resp = await fetch(`/client/bots/{bot_id}/campaigns/${{campaignId}}/recipients`);
            if (!resp.ok) {{
              tbody.innerHTML = '<tr><td colspan="5" style="text-align:center; padding:20px; color:var(--red);">Error al consultar los destinatarios con el servidor.</td></tr>';
              return;
            }}
            const data = await resp.json();
            const camp = data.campaign || {{}};
            const recs = data.recipients || [];

            countsEl.innerHTML = `
              <span class="badge" style="background:#e0f2fe; color:#0369a1; border:1px solid #bae6fd;">🔵 Aceptados Meta: <strong>${{camp.accepted_count || 0}}</strong></span>
              <span class="badge" style="background:#dcfce7; color:#15803d; border:1px solid #bbf7d0;">🟢 Entregados: <strong>${{camp.delivered_count || 0}}</strong></span>
              <span class="badge" style="background:#f3e8ff; color:#7e22ce; border:1px solid #e9d5ff;">🟣 Leídos: <strong>${{camp.read_count || 0}}</strong></span>
              <span class="badge" style="background:#fee2e2; color:#b91c1c; border:1px solid #fecaca;">🔴 Fallidos: <strong>${{camp.failed_count || 0}}</strong></span>
              <span class="badge" style="background:#f8fafc; color:#475569; border:1px solid #cbd5e1;">👥 Total: <strong>${{camp.total_recipients || recs.length}}</strong></span>
            `;

            if (recs.length === 0) {{
              tbody.innerHTML = '<tr><td colspan="5" style="text-align:center; padding:20px; color:var(--muted);">No hay destinatarios registrados en esta campaña.</td></tr>';
              return;
            }}

            let rowsHtml = '';
            for (const r of recs) {{
              let badgeHtml = '';
              const st = (r.status || 'pending').toLowerCase();
              if (st === 'read') {{
                badgeHtml = '<span class="badge" style="background:#f3e8ff; color:#7e22ce; border:1px solid #e9d5ff;">🟣 Leído</span>';
              }} else if (st === 'delivered') {{
                badgeHtml = '<span class="badge" style="background:#dcfce7; color:#15803d; border:1px solid #bbf7d0;">🟢 Entregado</span>';
              }} else if (st === 'accepted' || st === 'sent') {{
                badgeHtml = '<span class="badge" style="background:#e0f2fe; color:#0369a1; border:1px solid #bae6fd;">🔵 Aceptado Meta</span>';
              }} else if (st === 'failed') {{
                badgeHtml = '<span class="badge danger">🔴 Fallido</span>';
              }} else if (st === 'skipped_human_handoff') {{
                badgeHtml = '<span class="badge warning">Omitido (Asesor)</span>';
              }} else {{
                badgeHtml = `<span class="badge info">${{r.status}}</span>`;
              }}

              const wamidVal = r.wamid || '';
              const wamidShort = wamidVal ? `<span title="${{wamidVal}}" style="font-family:monospace; font-size:10.5px; background:#f1f5f9; padding:2px 5px; border-radius:4px; max-width:130px; display:inline-block; overflow:hidden; text-overflow:ellipsis; vertical-align:middle; cursor:pointer;" onclick="navigator.clipboard.writeText('${{wamidVal}}'); alert('WAMID copiado al portapapeles');">${{wamidVal.length > 18 ? wamidVal.substring(0, 8) + '...' + wamidVal.slice(-6) : wamidVal}}</span>` : '<span class="muted-text">-</span>';

              let datesHtml = '';
              if (r.read_at) datesHtml += `<div><small style="color:#7e22ce;">Leído: ${{r.read_at}}</small></div>`;
              if (r.delivered_at) datesHtml += `<div><small style="color:#15803d;">Entregado: ${{r.delivered_at}}</small></div>`;
              if (r.sent_at) datesHtml += `<div><small style="color:var(--muted);">Enviado: ${{r.sent_at}}</small></div>`;
              if (!datesHtml) datesHtml = '<span class="muted-text">-</span>';

              const errText = r.error_message || (r.error_data ? JSON.stringify(r.error_data) : '');
              const errCell = errText ? `<div style="color:#991b1b; font-size:11px; line-height:1.3; max-width:260px; word-break:break-word; background:#fee2e2; padding:4px 6px; border-radius:4px; border:1px solid #fca5a5;">${{errText}}</div>` : '<span style="color:#16a34a; font-size:11px; font-weight:600;">✓ Sin errores</span>';

              rowsHtml += `
                <tr style="border-bottom:1px solid #f1f5f9;">
                  <td style="padding:8px 6px;">
                    <strong>+${{r.wa_id}}</strong>
                    ${{r.contact_name ? `<br><small class="muted-text">${{r.contact_name}}</small>` : ''}}
                  </td>
                  <td style="padding:8px 6px;">${{badgeHtml}}</td>
                  <td style="padding:8px 6px;">${{wamidShort}}</td>
                  <td style="padding:8px 6px;">${{datesHtml}}</td>
                  <td style="padding:8px 6px;">${{errCell}}</td>
                </tr>
              `;
            }}
            tbody.innerHTML = rowsHtml;
          }} catch (e) {{
            console.error(e);
            alert('Error al desplegar detalle de destinatarios: ' + e);
          }}
        }}

        function closeCampaignRecipientsModal(event) {{
          if (event) event.preventDefault();
          const modal = document.getElementById('campaignRecipientsModal');
          if (modal) modal.classList.remove('active');
        }}

        function showTemplateDetailsB64(b64Str) {{
          try {{
            const t = JSON.parse(atob(b64Str));
            document.getElementById('modalTemplateName').innerText = t.name || 'Detalles';
            document.getElementById('modalTemplateLang').innerText = t.language || '-';
            
            const catBadge = document.getElementById('modalTemplateCat');
            catBadge.innerText = t.category || '-';
            
            const statusBadge = document.getElementById('modalTemplateStatus');
            const status = (t.status || '').toUpperCase();
            statusBadge.innerText = status === 'APPROVED' ? 'Aprobado' : (status === 'REJECTED' ? 'Rechazado' : t.status || '-');
            
            statusBadge.className = 'badge';
            if (status === 'APPROVED') statusBadge.classList.add('success');
            else if (status === 'REJECTED') statusBadge.classList.add('danger');
            else statusBadge.classList.add('warning');
            
            const previewEl = document.getElementById('modalTemplatePreview');
            previewEl.innerHTML = '';
            
            if (t.components && t.components.length > 0) {{
              t.components.forEach(c => {{
                const type = (c.type || '').toUpperCase();
                const div = document.createElement('div');
                div.style.marginBottom = '12px';
                
                let label = '';
                let content = c.text || '';
                
                if (type === 'HEADER') {{
                  const fmt = (c.format || 'TEXT').toUpperCase();
                  label = `Encabezado (${{fmt}})`;
                  if (fmt === 'IMAGE') {{
                    content = '[Imagen multimedia obligatoria en WhatsApp]';
                    if (c.example && c.example.header_handle) {{
                      content += `\nHandle: ${{c.example.header_handle[0]}}`;
                    }}
                  }} else if (fmt === 'VIDEO' || fmt === 'DOCUMENT') {{
                    content = `[Archivo multimedia ${{fmt}} obligatorio en WhatsApp]`;
                  }}
                }} else if (type === 'BODY') {{
                  label = 'Cuerpo';
                }} else if (type === 'FOOTER') {{
                  label = 'Pie de página';
                }} else if (type === 'BUTTONS') {{
                  label = 'Botones';
                  content = JSON.stringify(c.buttons, null, 2);
                }}
                
                if (label) {{
                  div.innerHTML = `<span style="font-size:10px; font-weight:700; color:var(--muted); text-transform:uppercase; display:block; margin-bottom:2px;">${{label}}</span>` + 
                                  `<div style="background:white; border:1px solid var(--line); border-radius:6px; padding:10px; white-space:pre-wrap; font-family:monospace; font-size:12px;">${{content}}</div>`;
                  previewEl.appendChild(div);
                }}
              }});
            }} else {{
              previewEl.innerText = 'Sin componentes de texto definidos.';
            }}
            
            const modal = document.getElementById('templateDetailsModal');
            modal.classList.add('active');
          }} catch (e) {{
            console.error(e);
            alert('Error al mostrar los detalles de la plantilla.');
          }}
        }}
        
        function closeTemplateDetailsModal(event) {{
          if (event) event.preventDefault();
          const modal = document.getElementById('templateDetailsModal');
          modal.classList.remove('active');
        }}
      </script>
    </div>
    """

    # 3. RENDER SECTIONS
    body_html = f"""
    <div class="header">
      <div>
        <h1>{html.escape(selected_bot["name"])}</h1>
        <p>Configuración del asistente inteligente para tu negocio</p>
      </div>
      <div class="header-actions">
        <span class="badge" style="background: #e0f2fe; color: #0369a1; border: 1px solid #bae6fd;">ID del Bot: {bot_id}</span>
        <form action="/client/bots/{bot_id}/toggle-status" method="post" class="inline" style="margin:0; padding:0;">
          <button type="submit" class="badge {bot_status_class} badge-toggle" style="border: none; cursor: pointer; display: inline-flex; gap: 6px; align-items: center;" title="{bot_status_title}">
            <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:{bot_dot_color};"></span>
            Bot: {bot_status_label}
          </button>
        </form>
        <span class="badge">WhatsApp: {html.escape(wa_info.get("display_phone_number") or "sin conectar")}</span>
      </div>
    </div>
    
    <!-- 1. TAF PANEL: INICIO -->
    <div id="panel-inicio" class="tab-panel active">
      <div class="grid-3" style="margin-bottom: 24px;">
        <div class="kpi-card">
          <div class="kpi-title">Chats Activos</div>
          <div class="kpi-value">{metrics.get("conversations", 0)}</div>
          <div class="kpi-status ok">Historial guardado</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-title">Mensajes Procesados</div>
          <div class="kpi-value">{metrics.get("messages", 0)}</div>
          <div class="kpi-status ok">Respuestas autónomas</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-title">Leads Registrados</div>
          <div class="kpi-value">{metrics.get("leads", 0)}</div>
          <div class="kpi-status ok">CRM de Leads</div>
        </div>
      </div>
      
      <div class="grid-cards">
        <div>
          <div class="card">
            <div class="card-header">
              <h2>Conversaciones Recientes</h2>
              <p>Últimos hilos de chat iniciados en WhatsApp</p>
            </div>
            {_render_conversations_table(recent_threads)}
          </div>
        </div>
        <div>
          <div class="card">
            <div class="card-header">
              <h2>Estado del Asistente</h2>
              <p>Estado operacional de tus servicios</p>
            </div>
            <div style="display:flex; flex-direction:column; gap:12px; margin-top:14px;">
              <div style="display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
                <span class="bold-text" style="font-size:13px;">WhatsApp Cloud API</span>
                <span class="badge {"success" if wa_info.get("phone_number_id") else "danger"}">
                  {"Conectado" if wa_info.get("phone_number_id") else "Desconectado"}
                </span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
                <span class="bold-text" style="font-size:13px;">Google Calendar</span>
                <span class="badge {"success" if calendar_status.get("enabled") else "warning"}">
                  {"Activo" if calendar_status.get("enabled") else "Inactivo"}
                </span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
                <span class="bold-text" style="font-size:13px;">Reglas de Escalado</span>
                <span class="badge {"success" if escalate_enabled else "warning"}">
                  {"Habilitado" if escalate_enabled else "Deshabilitado"}
                </span>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center;">
                <span class="bold-text" style="font-size:13px;">Base de Conocimiento</span>
                <span class="badge success">{len(knowledge_docs)} Docs</span>
              </div>
            </div>
          </div>
        </div>
    </div>
  </div>
"""

    # 1b. TAB PANEL: CONVERSACIONES
    cw_base_url = chatwoot_config.get("base_url") or "https://app.chatwoot.com"
    if chatwoot_enabled:
        cw_url = cw_base_url.rstrip("/")
        cw_account = chatwoot_config.get("account_id", "")
        # Render Chatwoot Iframe
        conversations_panel_html = f"""
        <div id="panel-conversations" class="tab-panel">
          <div class="card" style="margin-top: 20px; text-align: center; padding: 60px 20px;">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width: 48px; height: 48px; color: var(--primary); margin-bottom: 16px;"><path d="M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v8Z"/></svg>
            <h2>Bandeja de Chatwoot Activa</h2>
            <p style="color: var(--muted); margin-bottom: 24px; max-width: 500px; margin-left: auto; margin-right: auto;">Has configurado Chatwoot como tu bandeja principal. Todos los mensajes se están enviando directamente a tu cuenta externa. Haz clic en el botón de abajo para responder a tus clientes.</p>
            <a href="{html.escape(cw_url)}/app/accounts/{html.escape(cw_account)}/dashboard" target="_blank" class="btn" style="text-decoration: none; display: inline-flex; font-size: 15px; padding: 12px 24px;">
              Ir a Chatwoot <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="width:18px; height:18px; margin-left:8px;"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>
            </a>
          </div>
        </div>
        """
    else:
        conversations_panel_html = f"""
        <div id="panel-conversations" class="tab-panel">
          <div class="chatwoot-layout">
            <div class="chat-sidebar">
              <div class="chat-sidebar-header">
                Chats activos
                <span class="badge">{len(threads)}</span>
              </div>
              <div class="chat-list">
                {thread_items}
              </div>
            </div>
            <div class="chat-main">
              {chat_header}
              <div class="chat-messages">
                {bubble_html}
              </div>
            </div>
            {crm_sidebar}
          </div>
        </div>
        """

    body_html += conversations_panel_html + f"""
    <!-- 1c. TAB PANEL: CRM -->
    <div id="panel-crm" class="tab-panel">
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header">
          <h2>CRM de Leads</h2>
          <p>Mueve prospectos de no cualificados a calificados conforme avanza la venta.</p>
        </div>
      </div>
      <div class="tabs" style="margin-bottom:16px;">
        {crm_tabs_html}
      </div>
      <section class="table-wrap" style="background:white; border:1px solid var(--line); border-radius:12px; overflow:hidden; box-shadow:var(--shadow);">
        <table style="width:100%; border-collapse:collapse; text-align:left;">
          <thead>
            <tr style="background:#f8fafc; border-bottom:1px solid var(--line);">
              <th style="padding:14px 16px; font-weight:600; color:var(--muted); font-size:13px;">Prospecto</th>
              <th style="padding:14px 16px; font-weight:600; color:var(--muted); font-size:13px;">Negocio</th>
              <th style="padding:14px 16px; font-weight:600; color:var(--muted); font-size:13px;">Estado</th>
              <th style="padding:14px 16px; font-weight:600; color:var(--muted); font-size:13px;">Actualizado</th>
              <th style="padding:14px 16px; font-weight:600; color:var(--muted); font-size:13px;">Acciones</th>
            </tr>
          </thead>
          <tbody>
            {crm_rows}
          </tbody>
        </table>
      </section>
    </div>
    
    <!-- 2. TAB PANEL: WHATSAPP -->
    <div id="panel-whatsapp" class="tab-panel">
      <div class="grid-cards">
        <div class="panel">
          <div class="card">
            <div class="card-header">
              <h2>Meta Embedded Signup (Recomendado)</h2>
              <p>Vincula el número de WhatsApp de tu empresa de forma guiada y segura a través de Asistto como Tech Provider.</p>
            </div>
            
            <div style="margin:20px 0; padding:16px; background:#f0fdfa; border:1px solid #99f6e4; border-radius:8px;">
              <span class="bold-text" style="color:var(--primary-dark); font-size:14px; display:block; margin-bottom:6px;">Instrucciones para Embedded Signup:</span>
              <ol style="margin:0; padding-left:20px; font-size:13px; color:#1e293b; line-height:1.6;">
                <li>Haz clic en el botón verde "Abrir Embedded Signup" abajo.</li>
                <li>Inicia sesión con tu cuenta de negocio de Facebook.</li>
                <li>Selecciona el portafolio comercial de tu negocio y el WABA o número a vincular.</li>
                <li>Una vez completado, los datos de IDs se llenarán automáticamente en el formulario de la derecha. Revísalos y presiona "Guardar conexión".</li>
              </ol>
            </div>
            
            <div style="margin:16px 0; display:flex; flex-direction:column; gap:8px;">
              <span class="bold-text" style="font-size:12.5px; color:var(--text-main);">Modalidad de alta:</span>
              <div style="display:flex; flex-direction:column; gap:6px; font-size:13px;">
                <label style="display:flex; align-items:center; gap:8px; cursor:pointer;">
                  <input type="radio" name="clientSignupMode" value="standard" checked>
                  <span><strong>Número Nuevo / Directo Cloud API</strong> (Verificación SMS/Voz sin app móvil)</span>
                </label>
                <label style="display:flex; align-items:center; gap:8px; cursor:pointer;">
                  <input type="radio" name="clientSignupMode" value="coexistence">
                  <span><strong>Vincular App Móvil WhatsApp Business</strong> (Coexistencia con código QR)</span>
                </label>
              </div>
            </div>

            {f'''<div style="margin:14px 0; padding:12px 14px; background:#fffbeb; border:1px solid #fde68a; border-left:4px solid #f59e0b; border-radius:6px; font-size:13px; color:#92400e; line-height:1.5;">
              <strong>⚠️ Configuración de Meta pendiente en el servidor ({html.escape(meta_missing_str)}):</strong><br>
              Para usar el modal automático de Embedded Signup, se deben configurar estas variables en las variables de entorno de producción (Easypanel).<br>
              <em>Alternativa:</em> Si ya cuentas con tus IDs y Token de Meta Cloud API, puedes ingresarlos y guardarlos directamente en el formulario de la derecha.
            </div>''' if not meta_ready else ''}

            <div style="margin-top:16px;">
              <button class="btn whatsapp-btn" type="button" id="launchMetaSignup" {'disabled title="Falta configuración de Meta en el servidor"' if not meta_ready else ''}>Abrir Embedded Signup de Meta</button>
            </div>
            <div id="metaSignupStatus" class="sync-status">{'Falta configuración en el servidor: ' + html.escape(meta_missing_str) if not meta_ready else 'Esperando inicio de vinculación...'}</div>
          </div>
        </div>
        
        <div>
          <div class="card">
            <div class="card-header">
              <h2>Detalles de la Conexión</h2>
              <p>Completa o edita las credenciales de conexión del bot.</p>
            </div>
            <form method="post" action="/client/bots/{bot_id}/whatsapp/connect">
              <label>Authorization Code de Meta (si aplica)</label>
              <input id="metaAuthCode" name="authorization_code" autocomplete="off" placeholder="Llenado automáticamente">
              
              <label>Access Token (Manual o Temporal)</label>
              <div class="password-wrapper">
                <input type="password" name="access_token" placeholder="EAW..." autocomplete="new-password" value="{html.escape(access_token_val)}">
                <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
                </button>
              </div>
              
              <label>Business Portfolio ID</label>
              <input id="metaBusinessId" name="business_id" value="{html.escape(wa_info.get("business_id") or "")}">
              
              <label>WABA ID (WhatsApp Business Account)</label>
              <input id="metaWabaId" name="waba_id" value="{html.escape(wa_info.get("waba_id") or "")}">
              
              <label>Phone Number ID</label>
              <input id="metaPhoneId" name="phone_number_id" value="{html.escape(wa_info.get("phone_number_id") or "")}" placeholder="Llenado automáticamente">
              
              <label>Número de WhatsApp Visible</label>
              <input id="metaDisplayPhone" name="display_phone_number" value="{html.escape(wa_info.get("display_phone_number") or "")}" placeholder="+52...">
              
              <div style="margin-top:20px;">
                <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar conexión cifrada</button>
              </div>
            </form>
          </div>
        </div>
      </div>

      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <h2>Control por WhatsApp</h2>
          <p>Autoriza números del propietario para pausar o reanudar únicamente este bot.</p>
        </div>
        <form method="post" action="/client/bots/{bot_id}/whatsapp/admin-phones">
          <label>Números administradores</label>
          <textarea name="admin_phone_numbers" rows="4" placeholder="5215512345678&#10;5215598765432">{html.escape(admin_phone_numbers_text)}</textarea>
          <p class="muted-text" style="font-size:12px; margin-top:6px;">Escribe un número por línea, incluyendo código de país. Desde esos números envía <strong>Pausa</strong> o <strong>Sigue</strong> al WhatsApp de este bot.</p>
          <div style="margin-top:16px;">
            <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar números autorizados</button>
          </div>
        </form>
      </div>
      
      <div id="fb-root"></div>
      <script>
        (() => {{
          const app_id = "{meta_app_id}";
          const config_id = "{meta_config_id}";
          const graph_ver = "{meta_provider.graph_version()}";
          const status = document.getElementById("metaSignupStatus");
          let fbInitialized = false;

          function initMetaSdk() {{
            if (!app_id || !window.FB || fbInitialized) return;
            try {{
              FB.init({{ appId: app_id, cookie: true, xfbml: true, version: graph_ver }});
              fbInitialized = true;
            }} catch (e) {{
              console.error("Error al inicializar Meta FB SDK:", e);
            }}
          }}

          window.fbAsyncInit = function() {{
            initMetaSdk();
          }};

          if (window.FB) {{
            initMetaSdk();
          }}
          
          window.addEventListener("message", (event) => {{
            if (!event.origin.endsWith("facebook.com")) return;
            let data = event.data;
            try {{ if (typeof data === "string") data = JSON.parse(data); }} catch (_) {{ return; }}
            console.log("Meta postMessage:", data);
            
            const payload = data?.data || data || {{}};
            if (payload?.phone_number_id) document.getElementById("metaPhoneId").value = payload.phone_number_id;
            if (payload?.waba_id) document.getElementById("metaWabaId").value = payload.waba_id;
            if (payload?.business_id) document.getElementById("metaBusinessId").value = payload.business_id;
            if (payload?.display_phone_number) document.getElementById("metaDisplayPhone").value = payload.display_phone_number;
            if (payload?.phone_number_id) {{
              status.innerHTML = "<span class='sync-status ok'>Datos recibidos de Meta. Haz clic en 'Guardar conexión cifrada'.</span>";
            }}
          }});
          
          document.getElementById("launchMetaSignup")?.addEventListener("click", () => {{
            if (!app_id) {{
              status.innerHTML = "<span class='sync-status err'>Falta META_APP_ID en la configuración del servidor.</span>";
              return;
            }}
            if (!config_id) {{
              status.innerHTML = "<span class='sync-status err'>Falta META_CONFIG_ID (ID de configuración de WhatsApp) en el servidor.</span>";
              return;
            }}
            if (!window.FB) {{
              status.innerHTML = "<span class='sync-status err'>Meta SDK no ha terminado de cargar. Si tienes un bloqueador de anuncios activo, desactívalo temporalmente y recarga la página.</span>";
              return;
            }}

            initMetaSdk();

            const mode = document.querySelector('input[name="clientSignupMode"]:checked')?.value || "standard";
            const extras = mode === "coexistence"
              ? {{ featureType: "whatsapp_business_app_onboarding", sessionInfoVersion: "3", setup: {{}} }}
              : {{ setup: {{}} }};

            status.innerHTML = "<span class='sync-status'>Abriendo Embedded Signup (" + (mode === "coexistence" ? "Coexistencia QR" : "Número Nuevo / Directo") + ")...</span>";

            let popupResolved = false;
            const popupTimeout = setTimeout(() => {{
              if (!popupResolved) {{
                status.innerHTML = "<span class='sync-status err'>¿No se abrió la ventana de Meta? Revisa si tu navegador bloqueó ventanas emergentes (Pop-ups) para este sitio y permítelas en la barra de direcciones.</span>";
              }}
            }}, 7000);

            try {{
              FB.login((response) => {{
                popupResolved = true;
                clearTimeout(popupTimeout);
                const code = response?.authResponse?.code;
                if (code) {{
                  document.getElementById("metaAuthCode").value = code;
                  status.innerHTML = "<span class='sync-status'>Conexión autorizada por Meta. Obteniendo IDs automáticamente...</span>";
                  
                  // Auto-resolver los IDs consultando la Graph API a través del backend
                  fetch(`/client/bots/{bot_id}/whatsapp/resolve-code`, {{
                    method: "POST",
                    headers: {{ "Content-Type": "application/json" }},
                    body: JSON.stringify({{ code: code }})
                  }})
                  .then(r => r.json())
                  .then(res => {{
                    if (res && res.ok) {{
                      if (res.phone_number_id) document.getElementById("metaPhoneId").value = res.phone_number_id;
                      if (res.waba_id) document.getElementById("metaWabaId").value = res.waba_id;
                      if (res.business_id) document.getElementById("metaBusinessId").value = res.business_id;
                      if (res.display_phone_number) document.getElementById("metaDisplayPhone").value = res.display_phone_number;
                      status.innerHTML = "<span class='sync-status ok'>¡IDs obtenidos exitosamente! Haz clic en 'Guardar conexión cifrada' para finalizar.</span>";
                    }} else {{
                      status.innerHTML = "<span class='sync-status ok'>Código recibido. Haz clic en 'Guardar conexión cifrada' para sincronizar.</span>";
                    }}
                  }})
                  .catch(err => {{
                    console.warn("Error en resolve-code:", err);
                    status.innerHTML = "<span class='sync-status ok'>Código recibido. Haz clic en 'Guardar conexión cifrada'.</span>";
                  }});
                }} else {{
                  status.innerHTML = "<span class='sync-status err'>Meta canceló el flujo o no regresó código. Revisa permisos o configuración.</span>";
                }}
              }}, {{
                config_id: config_id,
                response_type: "code",
                override_default_response_type: true,
                extras: extras
              }});
            }} catch (err) {{
              popupResolved = true;
              clearTimeout(popupTimeout);
              console.error("Error al ejecutar FB.login:", err);
              status.innerHTML = "<span class='sync-status err'>Error al abrir Embedded Signup: " + (err?.message || err) + ". Revisa si el navegador bloqueó la ventana emergente.</span>";
            }}
          }});
        }})();
      </script>
      <script async defer crossorigin="anonymous" src="https://connect.facebook.net/en_US/sdk.js"></script>
    </div>
    
    <!-- 3. TAB PANEL: COMPORTAMIENTO (PROMPT) -->
    <div id="panel-prompt" class="tab-panel">
      {'' if prompt_row else '<div class="notice-banner error">Este bot no tiene un prompt activo. Permanecera bloqueado hasta publicar un comportamiento propio.</div>'}
        {render_prompt_workspace(bot_id, current_prompt_content, csrf_token, readonly=session["role"] == "client_viewer")}

      <style>
        /* Estilos para hacer EasyMDE más presentable y acorde al diseño */
        .editor-toolbar {{
          border: 1px solid var(--border-color) !important;
          border-bottom: none !important;
          border-radius: 8px 8px 0 0 !important;
          opacity: 1 !important;
          background: #f8fafc;
        }}
        .CodeMirror {{
          border: 1px solid var(--border-color) !important;
          border-radius: 0 0 8px 8px !important;
          font-family: 'Inter', system-ui, sans-serif !important;
          font-size: 13.5px !important;
          line-height: 1.6 !important;
          color: var(--text-main) !important;
        }}
        /* Reducir el tamaño gigantesco de los headers dentro del editor */
        .cm-s-easymde .cm-header-1 {{ font-size: 1.35em !important; font-weight: 700 !important; color: var(--primary-dark) !important; }}
        .cm-s-easymde .cm-header-2 {{ font-size: 1.25em !important; font-weight: 700 !important; color: var(--primary-dark) !important; }}
        .cm-s-easymde .cm-header-3 {{ font-size: 1.15em !important; font-weight: 600 !important; }}
        .cm-s-easymde .cm-header-4 {{ font-size: 1.05em !important; font-weight: 600 !important; }}
        .editor-preview {{
          font-family: 'Inter', system-ui, sans-serif !important;
          font-size: 14px !important;
          line-height: 1.6 !important;
          background: #f8fafc !important;
        }}
        .editor-preview h1 {{ font-size: 1.5em !important; margin-bottom: 0.5em; border-bottom: 1px solid var(--border-color); padding-bottom: 8px; }}
        .editor-preview h2 {{ font-size: 1.3em !important; margin-bottom: 0.5em; }}
        .editor-preview h3 {{ font-size: 1.1em !important; margin-bottom: 0.5em; }}
        .editor-toolbar button.active, .editor-toolbar button:hover {{
          background: var(--bg-hover) !important;
          border-radius: 4px;
        }}
      </style>
      <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/easymde/dist/easymde.min.css">
      <script src="https://cdn.jsdelivr.net/npm/dompurify@3/dist/purify.min.js"></script>
      <script src="https://cdn.jsdelivr.net/npm/easymde/dist/easymde.min.js"></script>
      <script>
        document.addEventListener("DOMContentLoaded", function() {{
          if (!window.EasyMDE || !window.DOMPurify) return;
          window.promptEditor = new EasyMDE({{
            element: document.getElementById('activePromptEditor'),
            spellChecker: false,
            minHeight: "350px",
            renderingConfig: {{ sanitizerFunction: function(rendered) {{ return DOMPurify.sanitize(rendered); }} }}
          }});
          window.promptEditor.codemirror.setOption("readOnly", {"true" if session["role"] == "client_viewer" else "false"});
        }});
      </script>
    </div>
    
    <!-- 4. TAB PANEL: HORARIOS -->
    <div id="panel-hours" class="tab-panel">
      <div class="card" style="max-width:840px;">
        <div class="card-header">
          <h2>Horarios de Atención y Agendado</h2>
          <p>Define las horas y días laborales del bot en las que está permitido programar llamadas o citas en tu calendario. Fuera de estas horas, el bot avisará de forma determinista al cliente.</p>
        </div>
        <form method="post" action="/client/bots/{bot_id}/hours">
          <div class="checkbox-group" style="margin-bottom:20px;">
            <input type="checkbox" name="enabled" id="hoursEnabledToggle" {"checked" if hours_enabled else ""}>
            <label for="hoursEnabledToggle" style="margin:0; font-size:14px; font-weight:600; cursor:pointer;">Activar restricción de horarios de atención para agendado</label>
          </div>
          
          <div style="border: 1px solid var(--line); border-radius:8px; overflow:hidden; background:white;">
            <div class="weekday-row" style="background:#f8fafc; font-weight:700; font-size:11px; text-transform:uppercase; color:var(--muted); border-bottom: 2px solid var(--line);">
              <div>Día</div>
              <div>¿Abierto?</div>
              <div>Hora Inicio</div>
              <div>Hora Cierre</div>
            </div>
            
            {_render_hours_rows(hours_config)}
          </div>
          
          <div style="margin-top:20px;">
            <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar horarios</button>
          </div>
        </form>
      </div>
    </div>
    
    <!-- 5. TAB PANEL: ESCALADO -->
    <div id="panel-escalate" class="tab-panel">
      <div class="card" style="max-width: 720px;">
        <div class="card-header">
          <h2>Reglas de Escalado Humano</h2>
          <p>Configura las condiciones bajo las cuales el bot debe detenerse y marcar la conversación para que un asesor humano tome el control en WhatsApp.</p>
        </div>
        
        <form method="post" action="/client/bots/{bot_id}/escalation">
          <div class="checkbox-group" style="margin-bottom:18px;">
            <input type="checkbox" name="enabled" id="escalateEnabledToggle" {"checked" if escalate_enabled else ""}>
            <label for="escalateEnabledToggle" style="margin:0; font-size:14px; font-weight:600; cursor:pointer;">Activar escalación humana de conversaciones</label>
          </div>
          
          <div style="margin-bottom:20px;">
            <label>Palabras clave o frases de activación (una por línea o separadas por comas)</label>
            <textarea name="keywords" style="min-height: 120px;" placeholder="Ej. queja, hablar con humano, operador, urgente, reclamo, costo extra">{html.escape(", ".join(escalate_config.get("keywords", [])))}</textarea>
            <p class="muted-text" style="margin-top:4px;">Si el usuario escribe cualquiera de estas frases, el bot registrará la escalación y se marcará en color rojo como 'pendiente' en el panel.</p>
          </div>
          
          <div class="checkbox-group" style="margin-bottom:14px;">
            <input type="checkbox" name="escalate_on_media" id="escalateOnMedia" {"checked" if escalate_config.get("escalate_on_media", True) else ""}>
            <label for="escalateOnMedia" style="margin:0; font-weight:500; cursor:pointer;">Escalar automáticamente si el cliente envía un archivo (imagen, audio, pdf, etc.)</label>
          </div>

          <div class="checkbox-group" style="margin-bottom:18px;">
            <input type="checkbox" name="escalate_when_agent_initiates" id="escalateWhenAgentInitiates" {"checked" if escalate_config.get("escalate_when_agent_initiates", False) else ""}>
            <label for="escalateWhenAgentInitiates" style="margin:0; font-weight:500; cursor:pointer;">Escalar cuando yo inicio o intervengo en la conversación</label>
            <p class="muted-text" style="margin:4px 0 0 24px; font-size:12px;">Si tú o tu equipo inician o intervienen desde WhatsApp Business o un dispositivo vinculado, el bot queda en silencio.</p>
          </div>

          <div class="form-group" style="margin-bottom:18px;">
            <label for="handoffExpirationHours" style="font-weight:600; display:block; margin-bottom:6px;">Ventana de silencio tras intervención o inicio del asesor</label>
            <select name="handoff_expiration_hours" id="handoffExpirationHours" class="form-control" style="width:100%; max-width:360px; padding:8px 10px; border-radius:6px; border:1px solid #cbd5e1;">
              <option value="24" {"selected" if int(escalate_config.get("handoff_expiration_hours", 24)) == 24 else ""}>24 horas (Recomendado - Ventana de WhatsApp)</option>
              <option value="12" {"selected" if int(escalate_config.get("handoff_expiration_hours", 24)) == 12 else ""}>12 horas</option>
              <option value="48" {"selected" if int(escalate_config.get("handoff_expiration_hours", 24)) == 48 else ""}>48 horas</option>
              <option value="72" {"selected" if int(escalate_config.get("handoff_expiration_hours", 24)) == 72 else ""}>72 horas (3 días)</option>
              <option value="0" {"selected" if int(escalate_config.get("handoff_expiration_hours", 24)) == 0 else ""}>Permanente (Hasta resolución o reanudación manual)</option>
            </select>
            <p class="muted-text" style="margin-top:4px; font-size:12px;">Si el asesor no envía nuevos mensajes durante este tiempo y el cliente vuelve a escribir, el bot se reactivará automáticamente.</p>
          </div>
          
          <div style="margin-top:20px;">
            <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar reglas de escalado</button>
          </div>
        </form>
      </div>
    </div>
    
    <!-- 6. TAB PANEL: CONOCIMIENTO -->
    <div id="panel-knowledge" class="tab-panel">
      <div class="grid-cards">
        <div class="card">
          <div class="card-header">
            <h2>Base de Conocimiento Activa</h2>
            <p>Información que el bot puede leer como contexto para contestar preguntas sobre precios, servicios, ubicaciones o preguntas frecuentes.</p>
          </div>
          <form method="post" action="/client/bots/{bot_id}/knowledge/reindex?csrf_token={html.escape(csrf_token)}" style="margin:0 0 14px;">
            <button class="btn secondary" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Reindexar base de conocimiento</button>
          </form>
          {_render_knowledge_table(knowledge_docs, bot_id, session["role"])}
        </div>
        
        <div>
          <div class="card">
            <div class="card-header">
              <h2>Agregar Documento o Archivo</h2>
              <p>Sube preguntas frecuentes, menús de servicio o políticas operativas. Puedes escribir texto directamente o subir un archivo.</p>
            </div>
            <form method="post" action="/client/bots/{bot_id}/knowledge" enctype="multipart/form-data">
              <label>Título del Documento (Opcional si subes archivo)</label>
              <input name="title" placeholder="Preguntas Frecuentes Dentales">
              
              <label>Contenido del Conocimiento (Escribe texto...)</label>
              <textarea name="content" style="min-height: 140px;" placeholder="Ej. &#10;¿Tienen estacionamiento? Sí, gratuito en plaza.&#10;¿Precios de Limpieza? Desde $500 MXN.&#10;¿Aceptan tarjeta? Sí, Visa y Mastercard."></textarea>
              
              <label style="margin-top:14px; display:block; font-weight:600;">...o Sube un Archivo (PDF, Word, MD, Excel, CSV)</label>
              <div style="display:flex; align-items:center; gap:10px; margin-top:6px;">
                <input type="file" id="knowledgeFileInput" name="file" accept=".pdf,.docx,.xlsx,.csv,.md,.txt" style="font-size:13px; color:var(--muted);">
                <button type="button" class="btn secondary" onclick="document.getElementById('knowledgeFileInput').value='';" style="padding:4px 8px; font-size:11px; margin:0; cursor:pointer;">Quitar archivo</button>
              </div>
              
              <div style="margin-top:18px;">
                <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar documento</button>
              </div>
            </form>
          </div>
        </div>
      </div>
    </div>
    
    <!-- 6b. TAB PANEL: PLANTILLAS -->
    {templates_panel_html}
    
    <!-- 6c. TAB PANEL: CONTACTOS -->
    {contacts_panel_html}
    
    <!-- 6d. TAB PANEL: CAMPAÑAS -->
    {campaigns_panel_html}
    
    <!-- 7. TAB PANEL: INTEGRACIONES -->
    <div id="panel-integrations" class="tab-panel">
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2>GitHub documental</h2>
            <p>Configura el repositorio, rama y carpeta donde viviran el prompt maestro, constitucion y documentos PBD.</p>
          </div>
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de GitHub</span>
            <span class="badge {"success" if github_enabled else "warning"}">
              {"Activo" if github_enabled else "Inactivo"}
            </span>
          </div>
          <p class="muted-text" style="font-size:13px; margin-bottom:16px;">Usa un contenedor general de Humanio con carpeta por cliente, o conecta el repositorio propio del cliente si es tecnico.</p>
          <button type="button" class="btn primary-btn" onclick="switchTab('github')" style="cursor:pointer;">Abrir configuracion GitHub</button>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Chatwoot (Bandeja Multicanal)</h2>
            <p>Conecta tu cuenta de Chatwoot para responder manualmente a tus clientes cuando la IA transfiere el chat.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de Integración</span>
            <span class="badge {"success" if chatwoot_ready else "warning"}">
              {"Conectado" if chatwoot_ready else ("Configuración incompleta" if chatwoot_enabled else "Desconectado")}
            </span>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/chatwoot">
            <div class="checkbox-group">
              <input type="checkbox" name="enabled" id="chatwootToggle" {"checked" if chatwoot_enabled else ""}>
              <label for="chatwootToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar Sincronización con Chatwoot</label>
            </div>
            
            <label>URL Base de Chatwoot</label>
            <input name="base_url" placeholder="https://app.chatwoot.com" value="{html.escape(chatwoot_config.get("base_url") or "")}">
            
            <div style="display:flex; gap:10px;">
              <div style="flex:1;">
                <label>Account ID</label>
                <input name="account_id" placeholder="Ej. 1" value="{html.escape(chatwoot_config.get("account_id") or "")}">
              </div>
              <div style="flex:1;">
                <label>Inbox ID</label>
                <input name="inbox_id" placeholder="Ej. 12" value="{html.escape(chatwoot_config.get("inbox_id") or "")}">
              </div>
            </div>
            
            <label>User API Token</label>
            <div class="password-wrapper">
              <input type="password" name="api_token" placeholder="Copia aquí el token" autocomplete="new-password" value="{html.escape(chatwoot_token_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">El token se guarda cifrado. Usa el icono del ojo para revisarlo.</span>

            <label>Webhook Signing Secret</label>
            <div class="password-wrapper">
              <input type="password" name="webhook_secret" placeholder="Secreto generado por Chatwoot" autocomplete="new-password" value="{html.escape(chatwoot_webhook_secret_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Crea el webhook en Chatwoot y copia aquí su secreto de firma. URL: <code>{html.escape(effective_base_url.rstrip("/") + f"/webhooks/chatwoot/{bot_id}")}</code></span>
            
            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar y probar Chatwoot</button>
            </div>
          </form>
        </div>

        {attention_card_html}
        <div class="card">
          <div class="card-header">
            <h2>Grok Bot</h2>
            <p>Conecta un bot dedicado de Grok para procesar mensajes y generar propuestas.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de Integración</span>
            <span class="badge {"success" if grok_ready else ("warning" if grok_enabled else "secondary")}">
              {"Conectado" if grok_ready else ("Configuración incompleta" if grok_enabled else "Desconectado")}
            </span>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/grok">
            <input type="hidden" name="permissions_present" value="1">
            <div class="checkbox-group" style="margin-bottom:12px;">
              <input type="checkbox" name="enabled" id="grokToggle" {"checked" if grok_enabled else ""}>
              <label for="grokToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar integración con Grok Bot</label>
            </div>
            
            <div style="margin: 0 0 16px 0; padding: 12px; background: var(--bg-card-subtle, #f8fafc); border-radius: 8px; border: 1px solid var(--border-color, #e2e8f0);">
              <span style="display:block; font-size:12px; font-weight:600; color:var(--text-main, #0f172a); margin-bottom:10px;">Permisos Granulares de Grok Bot:</span>
              
              <div class="checkbox-group" style="margin-bottom:10px;">
                <input type="checkbox" name="allow_campaigns" id="grokAllowCampaigns" {"checked" if grok_allow_campaigns else ""}>
                <label for="grokAllowCampaigns" style="margin:0; font-size:13px; cursor:pointer;">
                  <strong>Permitir a Grok Bot lanzar campañas (API REST)</strong>
                  <span style="display:block; font-size:11px; color:var(--muted, #64748b); font-weight:normal;">Autoriza a Grok a cargar prospectos y disparar plantillas masivas vía <code>/api/v1/bots/{bot_id}/campaigns</code>.</span>
                </label>
              </div>
              
              <div class="checkbox-group" style="margin-bottom:0; {"display:none;" if attention_policy is not None else ""}">
                <input type="checkbox" name="handle_inbound" id="grokHandleInbound" {"checked" if grok_handle_inbound else ""}>
                <label for="grokHandleInbound" style="margin:0; font-size:13px; cursor:pointer;">
                  <strong>Delegar atención a Grok Bot (configuración anterior)</strong>
                  <span style="display:block; font-size:11px; color:var(--muted, #64748b); font-weight:normal;">Se aplica mientras no guardes la selección central. Las reglas de enrutamiento y el agente externo tienen prioridad.</span>
                </label>

              </div>
              <p class="muted-text">El responsable de atención y los administradores se eligen en <a href="#attention-policy">Quién atiende WhatsApp</a>. Permitir campañas no cambia quién responde.</p>
            </div>
            
            <label>URL del Webhook (Grok Bot)</label>

            <input name="webhook_url" placeholder="https://api.grok.ejemplo/webhook" value="{html.escape(grok_config.get("webhook_url") or "")}">
            
            <label>Encabezado Authorization</label>
            <div class="password-wrapper">
              <input type="password" name="auth_header" placeholder="Ej. Bearer tu-token" autocomplete="new-password" value="{html.escape(grok_auth_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Se enviará como encabezado Authorization en cada POST hacia Grok.</span>

            <label>URL de Regreso</label>
            <input name="return_url" placeholder="{html.escape(effective_base_url.rstrip("/") + f"/webhooks/grok/{bot_id}")}" value="{html.escape(grok_config.get("return_url") or "")}">
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Grok nos va a llamar a esta URL con la respuesta: <code>{html.escape(effective_base_url.rstrip("/") + f"/webhooks/grok/{bot_id}")}</code></span>

            <label>Secreto de Validación</label>
            <div class="password-wrapper">
              <input type="password" name="webhook_secret" placeholder="Copia aquí el secreto" autocomplete="new-password" value="{html.escape(grok_webhook_secret_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Secreto que Grok debe enviar para autorizar la respuesta hacia WhatsApp y para consumir la API REST.</span>
            
            <div style="margin-top:12px; padding:12px; background:var(--bg-card-subtle, #f8fafc); border-radius:8px; border:1px solid var(--border-color, #e2e8f0); font-size:12px;">
              <strong style="color:var(--text-main, #0f172a);">Endpoints REST para Grok Bot / Prospección Externa:</strong>
              <p style="margin:4px 0 6px 0; color:var(--muted, #64748b);">Grok puede autenticarse con el Secreto de Validación (enviándolo en el encabezado <code>X-API-Key</code> o <code>Authorization: Bearer</code>) para:</p>
              <ul style="margin:0 0 0 16px; padding:0; color:var(--muted, #64748b); line-height:1.5;">
                <li><strong>Cargar prospectos:</strong> <code>POST /api/v1/bots/{bot_id}/contacts/batch</code></li>
                <li><strong>Lanzar campañas WhatsApp:</strong> <code>POST /api/v1/bots/{bot_id}/campaigns</code></li>
                <li><strong>Ver plantillas aprobadas:</strong> <code>GET /api/v1/bots/{bot_id}/templates</code></li>
                <li><strong>Documentación interactiva:</strong> <a href="/docs" target="_blank" style="color:var(--primary, #0284c7); text-decoration:underline;">Explorar Swagger UI (/docs)</a></li>
              </ul>
            </div>

            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Grok Bot</button>
            </div>
          </form>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Agente Externo (POS / Bot Propio)</h2>
            <p>Conecta sistemas de punto de venta (como KiwiPOS / RestaurantOS), e-commerce o agentes de n8n para atender WhatsApp directamente sin intermediación ni triangulación.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de la Integración</span>
            <span class="badge {"success" if external_agent_ready else ("warning" if external_agent_enabled else "neutral")}">
              {"Conectado" if external_agent_ready else ("Configuración incompleta" if external_agent_enabled else "Desconectado")}
            </span>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/external-agent">
            <div class="checkbox-group" style="margin-bottom:12px;">
              <input type="checkbox" name="enabled" id="externalAgentToggle" {"checked" if external_agent_enabled else ""}>
              <label for="externalAgentToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar Agente Externo</label>
            </div>
            
            <div style="margin: 0 0 16px 0; padding: 12px; background: var(--bg-card-subtle, #f8fafc); border-radius: 8px; border: 1px solid var(--border-color, #e2e8f0);">
              <span style="display:block; font-size:12px; font-weight:600; color:var(--text-main, #0f172a); margin-bottom:10px;">Control Conversacional y Coexistencia:</span>
              
              <div class="checkbox-group" style="margin-bottom:0; {"display:none;" if attention_policy is not None else ""}">
                <input type="checkbox" name="handle_inbound" id="externalAgentHandleInbound" {"checked" if external_agent_handle_inbound else ""}>
                <label for="externalAgentHandleInbound" style="margin:0; font-size:13px; cursor:pointer;">
                  <strong>Delegar atención al Agente Externo (configuración anterior)</strong>
                  <span style="display:block; font-size:11px; color:var(--muted, #64748b); font-weight:normal;">Al marcar esta casilla, Asistto silencia su IA nativa y no responde por su cuenta, permitiendo que tu bot externo (ej. KiwiPOS) atienda al cliente y registre comandas directamente en la POS.</span>
                </label>
              </div>
              <p class="muted-text">Elige este agente como responsable en <a href="#attention-policy">Quién atiende WhatsApp</a>. Los administradores pueden atenderse por separado en Grok Bot.</p>
            </div>
            
            <label>URL del Webhook de Entrada (Tu Sistema / KiwiPOS)</label>
            <input name="webhook_url" placeholder="https://paperclip-kiwirestaurante.yroec7.easypanel.host/v1/integrations/whatsapp/webhook" value="{html.escape(external_agent_config.get("webhook_url") or "")}">
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Endpoint oficial de tu sistema donde Asistto entregará los mensajes de los clientes en WhatsApp.</span>

            <label>Encabezado / Token de Salida (hacia tu Sistema)</label>
            <div class="password-wrapper">
              <input type="password" name="auth_header" placeholder="whsec_... o Bearer tu-token" autocomplete="new-password" value="{html.escape(external_agent_auth_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Firma secreta o token que Asistto enviará en el encabezado HTTP hacia tu sistema (ej. Webhook Secret de Entrada).</span>

            <label>Return URL de Asistto (URL de Salida para Meta WhatsApp Cloud API)</label>
            <div style="display:flex; gap:8px; align-items:center;">
              <input id="externalAgentReturnUrl" name="return_url" readonly style="background:var(--bg-card-subtle, #f8fafc); cursor:text; font-family:monospace; font-size:12px;" value="{html.escape(effective_base_url.rstrip("/") + f"/webhooks/external-agent/{bot_id}")}">
              <button type="button" class="btn secondary-btn" style="white-space:nowrap; padding:8px 14px;" onclick="navigator.clipboard.writeText(document.getElementById('externalAgentReturnUrl').value); this.innerText='¡Copiado!'; setTimeout(()=>this.innerText='Copiar', 2000);">Copiar</button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:4px; margin-bottom:12px;">Copia y pega esta URL exacta en tu sistema (ej. en el campo <i>Return URL de Asistto</i> en KiwiPOS) para que tu bot despache sus respuestas a WhatsApp.</span>

            <label>Token de Autorización de Salida (Bearer para Asistto)</label>
            <div class="password-wrapper">
              <input type="password" name="webhook_secret" placeholder="Copia aquí el token secreto compartido" autocomplete="new-password" value="{html.escape(external_agent_webhook_secret_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Token secreto que tu sistema enviará en el encabezado <code>Authorization: Bearer</code> al llamar a la Return URL.</span>

            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Agente Externo</button>
            </div>
          </form>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Agenda (Google Calendar)</h2>
            <p>Conecta la cuenta de Google Calendar de tu negocio para agendar de forma autónoma.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Habilidad de Calendario</span>
            <span class="badge {"success" if calendar_status.get("enabled") else "warning"}">
              {"Activa" if calendar_status.get("enabled") else "Inactiva"}
            </span>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/calendar">
            <div class="checkbox-group">
              <input type="checkbox" name="enabled" id="calendarSkillToggle" {"checked" if calendar_status.get("skill_enabled", True) else ""}>
              <label for="calendarSkillToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar reserva automática</label>
            </div>
            
            <label>Google Client ID</label>
            <input name="client_id" placeholder="12345-abcde.apps.googleusercontent.com" value="{html.escape(calendar_config.get("client_id") or "")}">
            
            <label>Google Client Secret</label>
            <div class="password-wrapper">
              <input type="password" name="client_secret" placeholder="Copia aquí el client secret" autocomplete="new-password" value="{html.escape(calendar_client_secret_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            
            <label>Google Refresh Token</label>
            <div class="password-wrapper">
              <input type="password" name="refresh_token" placeholder="1//0..." autocomplete="new-password" value="{html.escape(calendar_refresh_token_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            
            <label>Google Calendar ID</label>
            <input name="calendar_id" placeholder="ej. primary o email@gmail.com" value="{html.escape(calendar_config.get("calendar_id") or "primary")}">
            
            <label>Zona Horaria</label>
            <input name="timezone" placeholder="America/Chihuahua" value="{html.escape(calendar_config.get("timezone") or config.GOOGLE_CALENDAR_TIMEZONE)}">
            
            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Agenda</button>
            </div>
          </form>
        </div>
        
        <div class="card">
          <div class="card-header">
            <h2>Variables de Entorno (API / Webhook)</h2>
            <p>Configura variables dinámicas (Ej. <code>MERCADOPAGO_TOKEN</code>) para usarlas en llamadas externas reemplazando su nombre con llaves: <code>{{MERCADOPAGO_TOKEN}}</code>.</p>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/api">
            <label>URL Base del API (Opcional)</label>
            <input name="base_url" placeholder="https://api.miclinicadental.com/v1" value="{html.escape(api_config.get("base_url") or "")}">
            
            <div style="margin-top: 16px;">
              <label>Variables de Entorno</label>
              <div id="envVarsContainer" style="display:flex; flex-direction:column; gap:8px;">
                {env_rows_html}
              </div>
              <button type="button" class="btn secondary" style="margin-top:12px; font-size:12px;" onclick="addEnvVarRow()">+ Agregar Variable</button>
            </div>
            
            <div style="margin-top:24px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Variables</button>
            </div>
          </form>
          
          <script>
            function addEnvVarRow() {{
              const container = document.getElementById('envVarsContainer');
              const row = document.createElement('div');
              row.className = 'env-var-row';
              row.style.cssText = 'display:flex; gap:8px; align-items:center; margin-top:4px;';
              row.innerHTML = `
                <input name="env_key" placeholder="KEY (Ej. API_KEY)" style="flex:1; margin:0;" required>
                <div class="password-wrapper" style="flex:2;">
                  <input type="password" name="env_val" placeholder="Valor del secreto" autocomplete="new-password" style="margin:0;" required>
                  <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
                  </button>
                </div>
                <button type="button" class="btn secondary" style="padding:8px 12px; color:var(--red);" onclick="this.parentElement.remove()">X</button>
              `;
              container.appendChild(row);
            }}
          </script>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Enrutamiento Externo y Reglas de Omisión</h2>
            <p>Define números de teléfono de tu equipo (vendedores/agentes) para que el Bot de IA los ignore y desvíe sus mensajes automáticamente a tu Webhook.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de Enrutamiento</span>
            <span class="badge {"success" if routing_enabled else "warning"}">
              {"Activo" if routing_enabled else "Inactivo"}
            </span>
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/routing">
            <div class="checkbox-group" style="margin-bottom:12px;">
              <input type="checkbox" name="enabled" id="routingEnabledToggle" {"checked" if routing_enabled else ""}>
              <label for="routingEnabledToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar enrutamiento externo</label>
            </div>
            
            <div style="margin: 0 0 16px 0; padding: 12px; background: var(--bg-card-subtle, #f8fafc); border-radius: 8px; border: 1px solid var(--border-color, #e2e8f0);">
              <span style="display:block; font-size:12px; font-weight:600; color:var(--text-main, #0f172a); margin-bottom:8px;">Control de la IA y Delegación Total:</span>
              <div class="checkbox-group" style="margin-bottom:0; {"display:none;" if attention_policy is not None else ""}">
                <input type="checkbox" name="forward_all" id="routingForwardAllToggle" {"checked" if routing_forward_all else ""}>
                <label for="routingForwardAllToggle" style="margin:0; font-size:13px; cursor:pointer;">
                  <strong>Silenciar Bot de Asistto y desviar TODOS los mensajes al Webhook</strong>
                  <span style="display:block; font-size:11px; color:var(--muted, #64748b); font-weight:normal;">Al activar esta opción, Asistto no responderá con su prompt maestro y delegará todos los mensajes entrantes de WhatsApp a tu Webhook (app externa / wa-reader). Si está desactivado, solo se desviarán y omitirán los números listados abajo.</span>
                </label>
              </div>
              <p class="muted-text">Para enviar la atención general a esta aplicación, selecciónala en <a href="#attention-policy">Quién atiende WhatsApp</a>. Al guardar esa selección, la opción anterior de desviar todos deja de aplicarse; las reglas específicas por teléfono siguen activas.</p>
            </div>
            
            <label>URL del Webhook de Destino</label>
            <input name="webhook_url" placeholder="https://mi-sistema.com/webhook-whatsapp" value="{html.escape(routing_webhook_url or "")}">
            
            <label>Números de Teléfono a Excluir (Separados por comas)</label>
            <textarea name="phone_numbers" placeholder="Ej. 5216861234567, 5215559876543" style="min-height:80px; font-family:monospace; font-size:12.5px;">{html.escape(routing_phone_numbers or "")}</textarea>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Los mensajes entrantes de estos números serán desviados al Webhook y omitidos por la IA.</span>
            
            <div class="checkbox-group" style="margin-bottom:16px;">
              <input type="checkbox" name="save_history" id="routingSaveHistoryToggle" {"checked" if routing_save_history else ""}>
              <label for="routingSaveHistoryToggle" style="margin:0; font-weight:500; cursor:pointer; font-size:13px;">Registrar mensajes desviados en el historial del chat (lectura)</label>
            </div>
            
            <label>Token de Autenticación del Webhook (Opcional)</label>
            <div class="password-wrapper">
              <input type="password" name="webhook_auth_token" placeholder="Token secreto opcional" autocomplete="new-password" value="{html.escape(routing_webhook_auth_token_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Se enviará en la cabecera <code>X-Asistto-Secret-Token</code> y <code>Authorization: Bearer</code> para validar la llamada.</span>

            <label>Return URL de Asistto (URL para enviar respuestas a WhatsApp desde tu app)</label>
            <div style="display:flex; gap:8px; align-items:center; margin-bottom:12px;">
              <input id="routingReturnUrl" readonly style="background:var(--bg-card-subtle, #f8fafc); cursor:text; font-family:monospace; font-size:12px;" value="{html.escape(effective_base_url.rstrip("/") + f"/webhooks/external-agent/{bot_id}")}">
              <button type="button" class="btn secondary-btn" style="white-space:nowrap; padding:8px 14px;" onclick="navigator.clipboard.writeText(document.getElementById('routingReturnUrl').value); this.innerText='¡Copiado!'; setTimeout(()=>this.innerText='Copiar', 2000);">Copiar</button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Tu app externa puede hacer POST a esta URL con <code>{{"to": "telefono", "text": "mensaje"}}</code> y el token configurado arriba para enviar respuestas al cliente por WhatsApp.</span>
            
            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Enrutamiento</button>
            </div>
          </form>
        </div>
        
        {easybroker_card_html}
        {google_drive_card_html}
      </div>

      
      <!-- Skill Templates Catalog -->
      <div style="margin-top: 40px; margin-bottom: 20px; border-top: 1px solid var(--line); padding-top: 30px; width: 100%;">
        <h2 style="font-family:Outfit; font-size:22px; font-weight:700; color:var(--ink);">Catálogo de Habilidades Pre-construidas</h2>
        <p style="color:var(--muted); font-size:13.5px; margin-top:4px;">Instala plantillas listas para usar que automatizan integraciones comunes en este bot.</p>
      </div>
      <div class="grid-3" style="gap: 20px; width: 100%;">
        {_render_skill_templates(bot_id, session)}
      </div>
    </div>

    <!-- 8. TAB PANEL: GITHUB -->
    <div id="panel-github" class="tab-panel">
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2>GitHub documental</h2>
            <p>Conecta el contenedor donde viviran el prompt maestro, constitucion del agente y documentos PBD de este bot.</p>
          </div>

          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de GitHub</span>
            <span class="badge {"success" if github_enabled else "warning"}">
              {"Activo" if github_enabled else "Inactivo"}
            </span>
          </div>

          <form method="post" action="/client/bots/{bot_id}/integrations/github?csrf_token={html.escape(csrf_token)}">
            <div class="checkbox-group">
              <input type="checkbox" name="enabled" id="githubToggle" {"checked" if github_enabled else ""}>
              <label for="githubToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar GitHub para este bot</label>
            </div>

            <label>Modo</label>
            <select name="mode">
              <option value="humanio_managed" {"selected" if github_config.get("mode") == "humanio_managed" else ""}>Humanio configura el contenedor</option>
              <option value="client_owned" {"selected" if github_config.get("mode") == "client_owned" else ""}>Usar mi cuenta/repositorio</option>
            </select>

            <div style="display:flex; gap:10px;">
              <div style="flex:1;">
                <label>Owner / organizacion</label>
                <input name="owner" placeholder="humanio-digital" value="{html.escape(github_config.get("owner") or "")}">
              </div>
              <div style="flex:1;">
                <label>Repositorio</label>
                <input name="repo" placeholder="asistto-clientes" value="{html.escape(github_config.get("repo") or "")}">
              </div>
            </div>

            <div style="display:flex; gap:10px;">
              <div style="flex:1;">
                <label>Rama</label>
                <input name="branch" placeholder="main" value="{html.escape(github_config.get("branch") or "main")}">
              </div>
              <div style="flex:1;">
                <label>Carpeta base</label>
                <input name="base_path" placeholder="clients/mangoex" value="{html.escape(github_config.get("base_path") or "clients/{client_slug}")}">
              </div>
            </div>

            <label>Ruta Prompt maestro</label>
            <input name="prompt_path" value="{html.escape(github_config.get("prompt_path") or "prompts/master.md")}">

            <label>Ruta Constitucion / PBD principal</label>
            <input name="constitution_path" value="{html.escape(github_config.get("constitution_path") or "docs/pbd/constitucion.md")}">

            <label>Carpeta de documentos PBD</label>
            <input name="knowledge_path" value="{html.escape(github_config.get("knowledge_path") or "docs/pbd")}">

            <label>Direccion de sincronizacion</label>
            <select name="sync_direction">
              <option value="panel_to_github" {"selected" if github_config.get("sync_direction") == "panel_to_github" else ""}>Panel a GitHub</option>
              <option value="github_to_panel" {"selected" if github_config.get("sync_direction") == "github_to_panel" else ""}>GitHub a panel</option>
              <option value="bidirectional_manual" {"selected" if github_config.get("sync_direction") == "bidirectional_manual" else ""}>Manual en ambos sentidos</option>
            </select>

            <label>Token GitHub opcional</label>
            <div class="password-wrapper">
              <input type="password" name="github_token" placeholder="ghp_..." value="{html.escape(github_token_val)}" autocomplete="new-password">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">El token se guarda cifrado. Si Humanio administra la conexion general, puede quedar vacio.</span>

            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar GitHub</button>
            </div>
          </form>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Como se organiza</h2>
            <p>La forma recomendada es un contenedor privado general y una carpeta por cliente o bot.</p>
          </div>
          <div style="display:grid; gap:12px;">
            <div style="padding:12px; border:1px solid var(--line); border-radius:6px;">
              <strong>Humanio-managed</strong>
              <p class="muted-text">Humanio conserva el repo principal y configura cada carpeta del cliente.</p>
            </div>
            <div style="padding:12px; border:1px solid var(--line); border-radius:6px;">
              <strong>Cliente tecnico</strong>
              <p class="muted-text">El cliente puede elegir owner, repo y token si quiere controlar su propio repositorio.</p>
            </div>
            <div style="padding:12px; border:1px solid var(--line); border-radius:6px;">
              <strong>Sin secretos en GitHub</strong>
              <p class="muted-text">WhatsApp, OpenAI, Calendar y tokens se guardan cifrados en el panel o en variables del deploy.</p>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 9. TAB PANEL: MODO GATEWAY -->
    <div id="panel-gateway" class="tab-panel">
      {gateway_keys_html}
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <h2>Modo Gateway (Bot externo)</h2>
            <p>Asistto administra WhatsApp/Meta, plantillas y campañas; tu bot externo (ej. Grokbot) atiende mensajes de texto y audio entrante sin usar el prompt de Asistto.</p>
          </div>
          <div style="margin-bottom:16px; padding:12px; border:1px solid var(--line); border-radius:6px; display:flex; align-items:center; justify-content:space-between;">
            <span class="bold-text">Estado de Modo Gateway</span>
            <span class="badge {"success" if gateway_enabled else "warning"}">
              {"Activo (ROUTING_V2)" if gateway_enabled else "Inactivo"}
            </span>
          </div>

          <form method="post" action="/client/bots/{bot_id}/gateway?csrf_token={html.escape(csrf_token)}">
            <div class="checkbox-group">
              <input type="checkbox" name="gateway_enabled" id="gatewayToggle" value="on" {"checked" if gateway_enabled else ""}>
              <label for="gatewayToggle" style="margin:0; font-weight:600; cursor:pointer;">Activar Modo Gateway (silencia IA de Asistto y delega todo al webhook)</label>
            </div>

            <label>1. Webhook URL destino (donde recibe texto y audio tu bot externo)</label>
            <input name="webhook_url" placeholder="https://grokbot.tudominio.com/webhooks/asistto" value="{html.escape(gateway_webhook_url)}">

            <label>2. Plataforma / Preset</label>
            <select name="preset">
              <option value="grok_bot" {"selected" if gateway_preset == "grok_bot" else ""}>Grokbot (grok_bot)</option>
              <option value="webhook_custom" {"selected" if gateway_preset == "webhook_custom" else ""}>Webhook genérico (webhook_custom)</option>
              <option value="kiwipos" {"selected" if gateway_preset == "kiwipos" else ""}>KiwiPOS (kiwipos)</option>
            </select>

            <div class="checkbox-group" style="margin-top:14px;">
              <input type="checkbox" name="allow_campaigns" id="gatewayCampaignsToggle" value="on" {"checked" if gateway_allow_campaigns else ""}>
              <label for="gatewayCampaignsToggle" style="margin:0; cursor:pointer;">3. Permitir lanzar campañas y consultar plantillas con la misma llave</label>
            </div>

            <div style="margin-top:20px; display:flex; gap:10px;">
              <button class="btn primary-btn" type="submit" {"disabled" if session["role"] == "client_viewer" else ""}>Guardar Modo Gateway</button>
            </div>
          </form>
        </div>

        <div class="card">
          <div class="card-header">
            <h2>Contrato para tu bot externo</h2>
            <p>Usa <code>Authorization: Bearer &lt;reply_api_key&gt;</code> o <code>X-API-Key</code> en todos los endpoints:</p>
          </div>
          <div style="display:grid; gap:10px; font-size:13px;">
            <div style="padding:10px; border:1px solid var(--line); border-radius:6px;">
              <strong>Bot ID:</strong> <code>{bot_id}</code>
            </div>
            <div style="padding:10px; border:1px solid var(--line); border-radius:6px;">
              <strong>Responder / tomar / devolver:</strong><br>
              <code style="word-break:break-all;">POST {html.escape(gateway_base_url)}/api/v1/bots/{bot_id}/reply</code>
            </div>
            <div style="padding:10px; border:1px solid var(--line); border-radius:6px;">
              <strong>Descargar audio entrante:</strong><br>
              <code style="word-break:break-all;">GET {html.escape(gateway_base_url)}/api/v1/bots/{bot_id}/media/{{media_id}}</code>
            </div>
            <div style="padding:10px; border:1px solid var(--line); border-radius:6px;">
              <strong>Plantillas y Campañas:</strong><br>
              <code style="word-break:break-all;">GET {html.escape(gateway_base_url)}/api/v1/bots/{bot_id}/templates</code><br>
              <code style="word-break:break-all;">POST {html.escape(gateway_base_url)}/api/v1/bots/{bot_id}/campaigns</code>
            </div>
            <div class="muted-text" style="font-size:12px;">
              Estado de llaves: <code>reply_api_key</code> = {"configurada" if gateway_cfg.get("has_reply_api_key") else "pendiente"},
              <code>hmac_secret</code> = {"configurada" if gateway_cfg.get("has_hmac_secret") else "pendiente"}.
            </div>
            {gateway_rotate_btn_html}
          </div>
        </div>
      </div>
    </div>
    """
    
    return HTMLResponse(_layout(
        title="Panel",
        body=body_html,
        session=session,
        active_tab=tab,
        notice=notice_html,
        bots_list=bots,
        selected_bot_id=bot_id,
        chatwoot_enabled=chatwoot_enabled,
        cw_base_url=cw_base_url,
        cw_account=cw_account,
    ))

def _render_conversations_table(threads: list) -> str:
    if not threads:
        return '<div style="padding:28px 0; text-align:center; color:var(--muted)">Sin conversaciones registradas todavía.</div>'
        
    rows = ""
    for thread in threads:
        wa_id = thread["wa_id"]
        last_role = thread["last_role"]
        last_content = thread["last_content"] or ""
        role_badge = '<span class="badge" style="padding:2px 6px; font-size:10px;">Cliente</span>' if last_role == "user" else '<span class="badge success" style="padding:2px 6px; font-size:10px;">Bot</span>'
        
        display_name = thread["nombre"] or wa_id
        lead_badge = ""
        status = thread["qualification_status"] or "en_progreso"
        if status == "calificado":
            lead_badge = '<span class="badge success" style="padding:2px 6px; font-size:10px;">Calificado</span>'
        elif status == "descalificado":
            lead_badge = '<span class="badge danger" style="padding:2px 6px; font-size:10px;">Descalificado</span>'
        else:
            lead_badge = '<span class="badge warning" style="padding:2px 6px; font-size:10px;">En progreso</span>'
            
        rows += f"""
        <tr>
          <td style="font-weight:600; font-size:13px; width:180px;">{html.escape(display_name)}<br><span class="muted-text" style="font-size:11px;">{html.escape(wa_id)}</span></td>
          <td style="font-size:13px; max-width:320px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">{role_badge} {html.escape(last_content[:100])}</td>
          <td style="width:120px; text-align:right;">{lead_badge}</td>
        </tr>
        """
        
    return f"""
    <div style="overflow-x:auto;">
      <table style="width:100%;">
        <thead>
          <tr>
            <th>Contacto</th>
            <th>Último mensaje</th>
            <th style="text-align:right;">CRM</th>
          </tr>
        </thead>
        <tbody>
          {rows}
        </tbody>
      </table>
    </div>
    """

def _render_hours_rows(config_data: dict) -> str:
    days = [
        ("lunes", "Lunes"),
        ("martes", "Martes"),
        ("miercoles", "Miércoles"),
        ("jueves", "Jueves"),
        ("viernes", "Viernes"),
        ("sabado", "Sábado"),
        ("domingo", "Domingo"),
    ]
    
    rows_html = ""
    for key, label in days:
        day_cfg = config_data.get(key, {})
        is_open = day_cfg.get("open", key not in ("sabado", "domingo"))
        start_time = day_cfg.get("start", "09:00")
        end_time = day_cfg.get("end", "18:00")
        
        rows_html += f"""
        <div class="weekday-row">
          <div class="bold-text" style="font-size:14px;">{label}</div>
          <div>
            <input type="checkbox" name="open_{key}" {"checked" if is_open else ""} style="width:18px; height:18px; accent-color:var(--primary); cursor:pointer;">
          </div>
          <div>
            <input type="text" name="start_{key}" value="{html.escape(start_time)}" style="max-width:110px; text-align:center; padding:6px 10px;" placeholder="09:00">
          </div>
          <div>
            <input type="text" name="end_{key}" value="{html.escape(end_time)}" style="max-width:110px; text-align:center; padding:6px 10px;" placeholder="18:00">
          </div>
        </div>
        """
    return rows_html

def _render_knowledge_table(docs: list, bot_id: int, role: str) -> str:
    if not docs:
        return '<div style="padding:28px 0; text-align:center; color:var(--muted)">No tienes documentos de conocimiento activos. Agrega uno a la derecha.</div>'
        
    rows = ""
    for doc in docs:
        title = doc["title"]
        content = doc["content"]
        created_at = doc.get("created_at")
        dt_str = created_at.strftime("%d/%m/%Y") if created_at else "-"
        is_directory = is_private_directory_title(title)
        chunk_count = int(doc.get("chunk_count") or 0)
        embedded_count = int(doc.get("embedded_chunk_count") or 0)
        vector_enabled = bool(doc.get("vector_enabled"))
        if is_directory:
            index_status = '<span class="badge success">Directorio privado</span><br><span class="muted-text" style="font-size:11px;">Coincidencia exacta; fuera del RAG</span>'
        elif doc.get("index_status") == "pending":
            index_status = '<span class="badge warning">Pendiente</span><br><span class="muted-text" style="font-size:11px;">Requiere indexación</span>'
        elif doc.get("index_status") == "failed":
            safe_error = html.escape(str(doc.get("index_error") or "No fue posible indexar el documento."))
            index_status = f'<span class="badge danger">Fallido</span><br><span class="muted-text" style="font-size:11px;">{safe_error}</span>'
        elif doc.get("index_status") == "partial":
            vector_label = f" · {embedded_count} embeddings" if vector_enabled else " · búsqueda textual"
            safe_error = html.escape(str(doc.get("index_error") or "Algunos embeddings no estuvieron disponibles."))
            index_status = f'<span class="badge warning">Parcial</span><br><span class="muted-text" style="font-size:11px;">{chunk_count} fragmentos{vector_label}<br>{safe_error}</span>'
        elif chunk_count:
            vector_label = (
                f" · {embedded_count} embeddings"
                if vector_enabled
                else " · búsqueda textual"
            )
            index_status = f'<span class="badge success">Indexado</span><br><span class="muted-text" style="font-size:11px;">{chunk_count} fragmentos{vector_label}</span>'
        else:
            index_status = '<span class="badge warning">Sin fragmentos</span>'
        
        archive_form = ""
        if role in ("agency_admin", "client_admin"):
            archive_form = f"""
            <form method="post" action="/client/bots/{bot_id}/knowledge/{doc["id"]}/archive" style="display:inline;">
              <button class="btn secondary" style="padding:5px 10px; font-size:11px; color:var(--red); border-color:rgba(225, 29, 72, 0.2); background:#fff5f5;" type="submit">Archivar</button>
            </form>
            """
            
        rows += f"""
        <tr>
          <td style="font-weight:600; font-size:13.5px; width:220px;">{html.escape(title)}<br><span class="muted-text" style="font-size:11px;">Creado: {dt_str}</span></td>
          <td style="font-size:12.5px; color:var(--muted); max-width:380px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">{html.escape(content[:160])}</td>
          <td style="width:170px;">{index_status}</td>
          <td style="width:100px; text-align:right;">{archive_form}</td>
        </tr>
        """
        
    return f"""
    <div style="overflow-x:auto;">
      <table style="width:100%;">
        <thead>
          <tr>
            <th>Documento</th>
            <th>Previsualización</th>
            <th>Recuperación</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rows}
        </tbody>
      </table>
    </div>
    """

# --- POST ENDPOINTS FOR SAVING CLIENT CONFIGURATIONS ---

@router.post("/bots/{bot_id}/whatsapp/resolve-code")
async def client_whatsapp_resolve_code(
    request: Request,
    bot_id: int,
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    try:
        body = await request.json()
        code = (body.get("code") or "").strip()
        if not code:
            return JSONResponse({"ok": False, "error": "Falta el código de autorización."}, status_code=400)

        token = await meta_provider.exchange_code_for_token(code)
        details = await meta_provider.resolve_meta_details_from_token(token)
        return JSONResponse({
            "ok": True,
            "access_token": token,
            "waba_id": details.get("waba_id", ""),
            "phone_number_id": details.get("phone_number_id", ""),
            "display_phone_number": details.get("display_phone_number", ""),
            "business_id": details.get("business_id", ""),
        })
    except Exception as exc:
        log.exception(f"Error resolviendo código de Meta para bot {bot_id}")
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)


@router.post("/bots/{bot_id}/whatsapp/connect")
async def client_whatsapp_connect(
    request: Request,
    bot_id: int,
    authorization_code: str = Form(""),
    access_token: str = Form(""),
    business_id: str = Form(""),
    waba_id: str = Form(""),
    phone_number_id: str = Form(""),
    display_phone_number: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    try:
        await meta_provider.connect_bot_from_embedded_signup(
            meta_provider.MetaConnectionInput(
                bot_id=bot_id,
                phone_number_id=phone_number_id.strip(),
                display_phone_number=display_phone_number.strip(),
                waba_id=waba_id.strip(),
                business_id=business_id.strip(),
                authorization_code=authorization_code.strip(),
                access_token=access_token.strip(),
            )
        )
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=whatsapp&saved=1", status_code=302)
    except Exception as exc:
        log.exception("Error vinculando WhatsApp desde panel cliente")
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=whatsapp&saved=err", status_code=302)


@router.post("/bots/{bot_id}/whatsapp/admin-phones")
async def client_whatsapp_admin_phones_save(
    request: Request,
    bot_id: int,
    admin_phone_numbers: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    raw_numbers = re.split(r"[,;\n\r]+", admin_phone_numbers)
    normalized: list[str] = []
    for raw_number in raw_numbers:
        if not raw_number.strip():
            continue
        phone_number = bot_control.normalize_admin_phone(raw_number)
        if not 10 <= len(phone_number) <= 15:
            error = quote("Ingresa números válidos de 10 a 15 dígitos con código de país.")
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=whatsapp&saved=err_{error}",
                status_code=302,
            )
        if phone_number not in normalized:
            normalized.append(phone_number)

    if len(normalized) > 10:
        error = quote("Puedes autorizar como máximo 10 números por bot.")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=whatsapp&saved=err_{error}",
            status_code=302,
        )

    await db.replace_bot_admin_phones(bot_id, normalized)
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=whatsapp&saved=1",
        status_code=302,
    )

@router.post("/bots/{bot_id}/prompt/save")
async def client_prompt_save(
    request: Request,
    bot_id: int,
    prompt: str = Form(...),
    pbd_constitution: str | None = Form(None),
    pbd_specs: str | None = Form(None),
    pbd_test_suite: str | None = Form(None),
    prompt_format: str = Form("pbd"),
    review_receipt: str = Form(""),
    review_required: str = Form("0"),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    clean = prompt.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="El prompt no puede estar vacío")

    if review_required == "1" or (isinstance(review_receipt, str) and review_receipt):
        try:
            receipt = prompt_changes.read_receipt(review_receipt, bot_id, str(session["user"]))
            await prompt_change_store.publish(bot_id, receipt, prompt)
        except prompt_changes.ChangeError as exc:
            message = quote(str(exc)[:900])
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=prompt&saved=err_{message}", status_code=302)
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=prompt&saved=1", status_code=302)

    if prompt_format == "single_prompt":
        report = pbd_validation.validate_single_prompt(clean, for_publish=True)
        if not report.valid:
            message = quote(" ".join(report.errors)[:900])
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=prompt&saved=err_{message}", status_code=302,
            )
        # Publishing creates a new version; the previous PBD bundle stays archived.
        await db.publish_bot_prompt(bot_id, report.master_xml)
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=prompt&saved=1", status_code=302)
    
    pbd_constitution, pbd_specs, pbd_test_suite, clean = pbd_validation.auto_heal_pbd_bundle(
        pbd_constitution, pbd_specs, pbd_test_suite, clean
    )
    
    report = pbd_validation.validate_pbd_bundle(
        pbd_constitution,
        pbd_specs,
        pbd_test_suite,
        clean,
        allow_constitution_change=True,
        for_publish=True,
    )
    if not report.valid:
        message = quote(pbd_validation.validation_error_message(report)[:900])
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=prompt&saved=err_{message}",
            status_code=302,
        )
    await db.publish_bot_prompt(
        bot_id,
        report.master_xml,
        pbd_constitution,
        pbd_specs,
        pbd_test_suite,
    )
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=prompt&saved=1", status_code=302)

@router.post("/bots/{bot_id}/prompt/assist", response_class=JSONResponse)
async def client_prompt_assist(
    request: Request,
    bot_id: int,
    instruction: str = Form(...),
    current_prompt: str = Form(""),
    pbd_constitution: str = Form(""),
    pbd_specs: str = Form(""),
    pbd_test_suite: str = Form(""),
    mode: str = Form("auto"),
    auto_publish: str | None = Form(None),
    allow_constitution_change: str | None = Form(None),
    review_receipt: str = Form(""),
):
    session = _require_client_login(request)
    bot = await _require_bot_editor(session, bot_id)
    try:
        if mode == "guarded_prompt":
            context = await prompt_change_store.get_context(bot_id)
            result = await prompt_changes.assist_changes(
                context=context, bot_id=bot_id, actor=str(session["user"]),
                current_prompt=current_prompt, instruction=instruction,
                receipt=review_receipt if isinstance(review_receipt, str) else "",
            )
            return JSONResponse(result)
        if mode == "single_prompt":
            previous = await db.get_active_bot_prompt(bot_id) or {}
            # Legacy rules come from this bot's stored version, never from a hidden UI editor.
            pbd_constitution = previous.get("pbd_constitution") or ""
            pbd_specs = previous.get("pbd_specs") or ""
            pbd_test_suite = previous.get("pbd_test_suite") or ""
        knowledge_docs = await db.list_bot_knowledge(bot_id, active_only=True)
        integrations = await db.list_bot_integrations(bot_id)
        skills = await db.list_bot_skills(bot_id)
        result = await prompt_assistant.assist_prompt(
            bot=bot,
            current_prompt=current_prompt,
            pbd_constitution=pbd_constitution,
            pbd_specs=pbd_specs,
            pbd_test_suite=pbd_test_suite,
            instruction=instruction,
            knowledge_docs=knowledge_docs,
            integrations=integrations,
            skills=skills,
            mode=mode,
            allow_constitution_change=(
                allow_constitution_change in ("true", "1", "on")
            ),
        )
        # Kept as a compatibility form field, but AI generation never publishes.
        _ = auto_publish
        result["published"] = False
        result["publication_requires_review"] = True
        return JSONResponse(result)
    except prompt_changes.ChangeError as exc:
        return JSONResponse({"ok": False, "blocked": True, "blocked_reason": str(exc)}, status_code=400)
    except prompt_assistant.PromptAssistantError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except Exception as exc:
        return JSONResponse({"ok": False, "error": prompt_assistant.safe_error(exc)}, status_code=502)

@router.get("/bots/{bot_id}/prompt/pbd/export")
async def client_prompt_pbd_export(request: Request, bot_id: int):
    session = _require_client_login(request)
    bot = await _require_bot_editor(session, bot_id)
    prompt_row = await db.get_active_bot_prompt(bot_id)

    bot_name = (bot.get("name") or f"bot_{bot_id}").lower().replace(" ", "_")
    
    constitution = (prompt_row.get("pbd_constitution") or "").strip() if prompt_row else ""
    specs = (prompt_row.get("pbd_specs") or "").strip() if prompt_row else ""
    test_suite = (prompt_row.get("pbd_test_suite") or "").strip() if prompt_row else ""
    master_prompt = (prompt_row.get("content") or "").strip() if prompt_row else ""
    
    import io
    import zipfile
    from fastapi.responses import Response

    report = pbd_validation.validate_pbd_bundle(
        constitution,
        specs,
        test_suite,
        master_prompt,
        allow_constitution_change=True,
        for_publish=False,
    )
    if not report.valid:
        return Response(
            content=(
                "El paquete PBD está incompleto o es inválido y no puede exportarse.\n"
                + "\n".join(f"- {error}" for error in report.errors)
            ),
            status_code=409,
            media_type="text/plain; charset=utf-8",
        )
    
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        zip_file.writestr("docs/pbd/01-constitution.md", constitution)
        zip_file.writestr("docs/pbd/02-behavior-specs.md", specs)
        zip_file.writestr("docs/pbd/03-test-suite.md", test_suite)
        zip_file.writestr("docs/pbd/04-master-prompt.md", master_prompt)
        zip_file.writestr("prompts/master.xml", report.master_xml)
        zip_file.writestr(
            "manifest.json",
            json.dumps(
                {
                    "schema_version": "1.0",
                    "bot_id": bot_id,
                    "bot_name": bot.get("name"),
                    "prompt_id": prompt_row.get("id") if prompt_row else None,
                    "prompt_version": prompt_row.get("version") if prompt_row else None,
                    "methodology": {
                        "source": prompt_assistant.PBD_SKILL_SOURCE,
                        "commit": prompt_assistant.PBD_SKILL_COMMIT,
                    },
                    "validation": report.to_dict(),
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        
    zip_buffer.seek(0)
    filename = f"pbd_{bot_name}_docs.zip"
    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/bots/{bot_id}/hours")
async def client_hours_save(request: Request, bot_id: int, enabled: str | None = Form(None)):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    # Parse form parameters for each weekday
    days = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
    hours_config = {}
    form_data = await request.form()
    
    for day in days:
        is_open = form_data.get(f"open_{day}") == "on"
        start_time = str(form_data.get(f"start_{day}") or "09:00").strip()
        end_time = str(form_data.get(f"end_{day}") or "18:00").strip()
        
        # Validar formato HH:MM
        if not re.match(r"^\d{2}:\d{2}$", start_time) or not re.match(r"^\d{2}:\d{2}$", end_time):
            return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=hours&saved=err", status_code=302)
            
        hours_config[day] = {
            "open": is_open,
            "start": start_time,
            "end": end_time
        }
        
    await db.upsert_bot_skill(
        bot_id=bot_id,
        skill_type="business_hours",
        enabled=enabled == "on",
        config_data=hours_config
    )
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=hours&saved=1", status_code=302)

@router.post("/bots/{bot_id}/escalation")
async def client_escalation_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    keywords: str = Form(""),
    escalate_on_media: str | None = Form(None),
    escalate_when_agent_initiates: str | None = Form(None),
    handoff_expiration_hours: int = Form(24),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    # Process comma-separated, semicolon-separated or newline-separated keywords
    words_list = []
    for chunk in re.split(r"[,\n;]", keywords):
        clean = chunk.strip().strip('"\'“”‘’').strip().lower()
        if clean:
            words_list.append(clean)
            
    try:
        exp_hours = max(0, int(handoff_expiration_hours))
    except (ValueError, TypeError):
        exp_hours = 24

    escalation_config = {
        "keywords": words_list,
        "escalate_on_media": escalate_on_media == "on",
        "escalate_when_agent_initiates": escalate_when_agent_initiates == "on",
        "handoff_expiration_hours": exp_hours,
    }
    
    await db.upsert_bot_skill(
        bot_id=bot_id,
        skill_type="escalation",
        enabled=enabled == "on",
        config_data=escalation_config
    )
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=escalate&saved=1", status_code=302)

@router.post("/bots/{bot_id}/knowledge")
async def client_knowledge_create(
    request: Request,
    bot_id: int,
    title: str = Form(""),
    content: str = Form(""),
    file: UploadFile | None = File(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    clean_title = title.strip()
    clean_content = content.strip()
    
    if file and file.filename:
        filename = file.filename
        _, ext = os.path.splitext(filename.lower())
        if ext not in (".pdf", ".docx", ".xlsx", ".csv", ".md", ".txt"):
            return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=err_ext", status_code=302)
        try:
            await file.seek(0)
            file_bytes = await file.read()
            if len(file_bytes) > config.KNOWLEDGE_UPLOAD_MAX_BYTES:
                return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=err_file_too_large", status_code=302)
            if len(file_bytes) > 0:
                parsed_text = file_parser.parse_file(file_bytes, filename)
                if not parsed_text.strip():
                    raise ValueError("El archivo está vacío o no contiene texto legible.")
                clean_content = parsed_text.strip()
                if not clean_title:
                    clean_title = filename
        except Exception as e:
            log.exception(f"Error parseando archivo: {filename}")
            return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=err_parse", status_code=302)
            
    if not clean_title or not clean_content:
        raise HTTPException(status_code=400, detail="El título y el contenido son obligatorios (o sube un archivo válido).")
        
    try:
        await db.create_bot_knowledge(
            bot_id=bot_id,
            title=clean_title,
            content=clean_content
        )
    except Exception as e:
        log.exception(f"Error guardando documento de conocimiento en base de datos: {clean_title}")
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=err", status_code=302)
        
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=1", status_code=302)

@router.post("/bots/{bot_id}/knowledge/{knowledge_id}/archive")
async def client_knowledge_archive(request: Request, bot_id: int, knowledge_id: int):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    success = await db.archive_bot_knowledge(bot_id, knowledge_id)
    if not success:
         raise HTTPException(status_code=404, detail="Documento no encontrado o no pertenece a tu bot.")
         
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=knowledge&saved=1", status_code=302)


@router.post("/bots/{bot_id}/knowledge/reindex")
async def client_knowledge_reindex(request: Request, bot_id: int):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    try:
        summary = await db.reindex_bot_knowledge(bot_id)
    except Exception:
        log.exception("Error reindexando conocimiento del bot %s", bot_id)
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=knowledge&saved=err_reindex",
            status_code=302,
        )
    saved = "reindexed" if not summary.get("partial") and not summary.get("failed") else "reindexed_partial"
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=knowledge&saved={saved}&count={summary.get('total', 0)}",
        status_code=302,
    )

@router.post("/bots/{bot_id}/toggle-status")
async def client_bot_toggle_status(request: Request, bot_id: int):
    session = _require_client_login(request)
    bot = await _require_bot_editor(session, bot_id)
    
    current_status = bot.get("status") or "active"
    new_status = "paused" if current_status == "active" else "active"
    
    await db.update_bot_status(bot_id, new_status)
    
    referer = request.headers.get("referer") or f"/client/app?bot_id={bot_id}"
    return RedirectResponse(referer, status_code=302)

@router.post("/bots/{bot_id}/integrations/calendar")
async def client_calendar_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    client_id: str = Form(...),
    client_secret: str = Form(""),
    refresh_token: str = Form(""),
    calendar_id: str = Form("primary"),
    timezone: str = Form("America/Chihuahua"),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    # Form data validation
    clean_cid = client_id.strip()
    clean_cal = calendar_id.strip() or "primary"
    clean_tz = timezone.strip() or "America/Chihuahua"
    
    # Search or create bot integration record
    integration = await db.get_active_bot_integration(bot_id, "google_calendar")
    
    config_data = {
        "client_id": clean_cid,
        "calendar_id": clean_cal,
        "timezone": clean_tz
    }
    
    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="google_calendar",
            name=integration["name"],
            config_data=config_data,
            enabled=enabled == "on"
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="google_calendar",
            name="Google Calendar Cliente",
            config_data=config_data,
            enabled=enabled == "on"
        )
        
    # Save secrets if provided
    import re
    clean_secret = client_secret.strip()
    if clean_secret and not re.match(r"^\*+$", clean_secret):
        encrypted_secret = secure_store.encrypt_secret(clean_secret)
        await db.upsert_integration_secret(integration_id, "client_secret", encrypted_secret)
        
    clean_refresh = refresh_token.strip()
    if clean_refresh and not re.match(r"^\*+$", clean_refresh):
        encrypted_refresh = secure_store.encrypt_secret(clean_refresh)
        await db.upsert_integration_secret(integration_id, "refresh_token", encrypted_refresh)
        
    # Sync status also in bot_skills (for enabling calendar)
    await db.upsert_bot_skill(
        bot_id=bot_id,
        skill_type="google_calendar",
        enabled=enabled == "on",
        config_data={}
    )
    
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)

@router.post("/bots/{bot_id}/integrations/api")
async def client_api_save(
    request: Request,
    bot_id: int,
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    form_data = await request.form()
    base_url = str(form_data.get("base_url", "")).strip()
    
    env_keys = form_data.getlist("env_key")
    env_vals = form_data.getlist("env_val")
        
    integration = await db.get_active_bot_integration(bot_id, "external_api")
    
    config_data = {
        "base_url": base_url,
    }
    
    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="external_api",
            name=integration["name"],
            config_data=config_data,
            enabled=True
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="external_api",
            name="API Cliente",
            config_data=config_data,
            enabled=True
        )
        
    # Handle dynamic secrets
    submitted_keys = []
    for k, v in zip(env_keys, env_vals):
        k_clean = str(k).strip()
        v_clean = str(v).strip()
        if not k_clean:
            continue
        submitted_keys.append(k_clean)
        
        # Only upsert if it's a new value (not the masked placeholder)
        if v_clean and not re.match(r"^\*+$", v_clean):
            encrypted_val = secure_store.encrypt_secret(v_clean)
            await db.upsert_integration_secret(integration_id, k_clean, encrypted_val)
            
    # Delete removed secrets
    existing_secrets = await db.list_integration_secrets(integration_id)
    for sec in existing_secrets:
        sec_name = sec["secret_name"]
        if sec_name not in submitted_keys:
            await db.delete_integration_secret(integration_id, sec_name)
        
    # Enable skill
    await db.upsert_bot_skill(
        bot_id=bot_id,
        skill_type="external_api",
        enabled=True,
        config_data={}
    )
    
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)

@router.post("/bots/{bot_id}/integrations/chatwoot")
async def client_chatwoot_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    base_url: str = Form(""),
    account_id: str = Form(""),
    inbox_id: str = Form(""),
    api_token: str = Form(""),
    webhook_secret: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    clean_base_url = base_url.strip()
    clean_account_id = account_id.strip()
    clean_inbox_id = inbox_id.strip()
    
    integration = await db.get_bot_integration_by_type(bot_id, "chatwoot")
    existing_secrets = {}
    if integration:
        existing_secrets = await db.get_integration_secret_values(int(integration["id"]))

    parsed_url = urlparse(clean_base_url)
    invalid_host = False
    if parsed_url.hostname:
        try:
            invalid_host = ipaddress.ip_address(parsed_url.hostname).is_private
        except ValueError:
            invalid_host = parsed_url.hostname.lower() in {"localhost", "localhost.localdomain"}
    if parsed_url.scheme != "https" or not parsed_url.hostname or invalid_host:
        message = quote("La URL de Chatwoot debe ser HTTPS y usar un dominio público.")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
            status_code=302,
        )
    if not clean_account_id.isdigit() or not clean_inbox_id.isdigit():
        message = quote("Account ID e Inbox ID deben ser números.")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
            status_code=302,
        )

    clean_api_token = api_token.strip()
    clean_webhook_secret = webhook_secret.strip()
    candidate_token = clean_api_token
    if not candidate_token or re.match(r"^\*+$", candidate_token):
        candidate_token = secure_store.decrypt_secret(existing_secrets.get("api_token", ""))
    candidate_webhook_secret = clean_webhook_secret
    if not candidate_webhook_secret or re.match(r"^\*+$", candidate_webhook_secret):
        candidate_webhook_secret = secure_store.decrypt_secret(
            existing_secrets.get("webhook_secret", "")
        )

    is_enabled = (enabled == "on")
    verified = False
    if is_enabled:
        if not candidate_token:
            message = quote("Falta el User API Token de Chatwoot.")
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
                status_code=302,
            )
        try:
            from app.chatwoot_client import ChatwootClient, ChatwootInboxNotFound

            inbox = await ChatwootClient(
                clean_base_url,
                clean_account_id,
                candidate_token,
            ).validate_inbox(clean_inbox_id)
            verified = str(inbox.get("id")) == clean_inbox_id
            channel_type = str(inbox.get("channel_type") or "").lower()
            if verified and "api" not in channel_type:
                message = quote("La bandeja seleccionada debe ser de tipo API.")
                return RedirectResponse(
                    f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
                    status_code=302,
                )
        except ChatwootInboxNotFound as exc:
            available = ", ".join(exc.available_ids) or "ninguno"
            message = quote(
                f"Inbox ID {clean_inbox_id} no existe en la cuenta "
                f"{clean_account_id}. IDs disponibles: {available}."
            )
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
                status_code=302,
            )
        except Exception:
            log.exception(
                "No se pudo validar Chatwoot para bot %s, cuenta %s, inbox %s",
                bot_id,
                clean_account_id,
                clean_inbox_id,
            )
            message = quote("Chatwoot rechazó la conexión. Revisa URL, IDs, token y permisos.")
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
                status_code=302,
            )
        if not verified:
            message = quote("El Inbox ID no coincide con la bandeja devuelta por Chatwoot.")
            return RedirectResponse(
                f"/client/app?bot_id={bot_id}&tab=integrations&saved=err_{message}",
                status_code=302,
            )
    
    config_data = {
        "base_url": clean_base_url,
        "account_id": clean_account_id,
        "inbox_id": clean_inbox_id,
        "verified": verified,
        "verified_at": datetime.now(timezone.utc).isoformat() if verified else None,
    }
    
    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="chatwoot",
            name=integration["name"],
            config_data=config_data,
            enabled=is_enabled
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="chatwoot",
            name="Chatwoot Bandeja",
            config_data=config_data,
            enabled=is_enabled
        )
        
    if clean_api_token and not re.match(r"^\*+$", clean_api_token):
        encrypted_token = secure_store.encrypt_secret(clean_api_token)
        await db.upsert_integration_secret(integration_id, "api_token", encrypted_token)
    if clean_webhook_secret and not re.match(r"^\*+$", clean_webhook_secret):
        encrypted_secret = secure_store.encrypt_secret(clean_webhook_secret)
        await db.upsert_integration_secret(
            integration_id,
            "webhook_secret",
            encrypted_secret,
        )

    saved_param = "1" if candidate_webhook_secret else "chatwoot_api_only"
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=integrations&saved={saved_param}",
        status_code=302,
    )


@router.post("/bots/{bot_id}/integrations/attention")
async def client_attention_save(
    request: Request,
    bot_id: int,
    default_handler: str = Form("asistto"),
    admin_grok_enabled: str | None = Form(None),
    admin_phone_numbers: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    if default_handler not in attention_routing.HANDLERS:
        raise HTTPException(status_code=400, detail="Selecciona un responsable de atención válido.")
    try:
        phones = attention_routing.parse_admin_phones(admin_phone_numbers)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    admin_enabled = admin_grok_enabled in ("on", "true", "1")
    if admin_enabled and not phones:
        raise HTTPException(status_code=400, detail="Agrega al menos un número de administrador.")
    required = set()
    if default_handler != "asistto":
        required.add("routing_rules" if default_handler == "routing_webhook" else default_handler)
    if admin_enabled:
        required.add("grok_bot")
    for kind in sorted(required):
        integration = await db.get_active_bot_integration(bot_id, kind)
        cfg = (integration or {}).get("config") or {}
        if not integration or not (cfg.get("webhook_url") or "").strip():
            raise HTTPException(status_code=400, detail=f"Configura y habilita la integración {kind} antes de seleccionarla.")
        secrets = await db.get_integration_secret_values(int(integration["id"]))
        return_key = "webhook_auth_token" if kind == "routing_rules" else "webhook_secret"
        if not secure_store.decrypt_secret(secrets.get(return_key) or ""):
            raise HTTPException(status_code=400, detail=f"Configura el secreto de retorno de {kind} para recibir sus respuestas.")
        if admin_enabled and kind == "grok_bot" and not secure_store.decrypt_secret(secrets.get("auth_header") or ""):
            raise HTTPException(status_code=400, detail="Configura Authorization de Grok Bot para enviar el contexto administrativo de forma autenticada.")
    config_data = {"version": 1, "default_handler": default_handler,
                   "admin_grok_enabled": admin_enabled, "admin_phone_numbers": phones}
    existing = await db.get_bot_integration_by_type(bot_id, "attention_policy")
    kwargs = dict(bot_id=bot_id, integration_type="attention_policy", name="Responsable de atención", config_data=config_data, enabled=True)
    if existing:
        await db.update_bot_integration(integration_id=int(existing["id"]), **kwargs)
    else:
        await db.create_bot_integration(**kwargs)
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)


@router.post("/bots/{bot_id}/integrations/grok")
async def client_grok_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    allow_campaigns: str | None = Form(None),
    handle_inbound: str | None = Form(None),
    permissions_present: str | None = Form(None),
    webhook_url: str = Form(""),
    auth_header: str = Form(""),
    return_url: str = Form(""),
    webhook_secret: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    clean_webhook_url = webhook_url.strip()
    clean_return_url = return_url.strip()
    clean_auth_header = auth_header.strip()
    clean_webhook_secret = webhook_secret.strip()

    is_enabled = (enabled == "on" or enabled == "true")

    config_data = {
        "webhook_url": clean_webhook_url,
        "return_url": clean_return_url,
    }

    def _is_truthy(v: Any) -> bool:
        if isinstance(v, str):
            return v.strip().lower() in ("on", "true", "1")
        return bool(v)

    def _is_explicit(v: Any) -> bool:
        return v is not None and not hasattr(v, "default")

    if _is_explicit(permissions_present) or _is_explicit(allow_campaigns) or _is_explicit(handle_inbound):
        config_data["allow_campaigns"] = _is_truthy(allow_campaigns) if _is_explicit(allow_campaigns) else False
        config_data["handle_inbound"] = _is_truthy(handle_inbound) if _is_explicit(handle_inbound) else False
    else:
        existing_integ = await db.get_bot_integration_by_type(bot_id, "grok_bot")
        if existing_integ and existing_integ.get("config"):
            prev_cfg = existing_integ["config"]
            if "allow_campaigns" in prev_cfg:
                config_data["allow_campaigns"] = prev_cfg["allow_campaigns"]
            if "handle_inbound" in prev_cfg:
                config_data["handle_inbound"] = prev_cfg["handle_inbound"]


    integration = await db.get_bot_integration_by_type(bot_id, "grok_bot")

    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="grok_bot",
            name="Grok Bot",
            config_data=config_data,
            enabled=is_enabled,
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="grok_bot",
            name="Grok Bot",
            config_data=config_data,
            enabled=is_enabled,
        )

    if clean_auth_header and not re.match(r"^\*+$", clean_auth_header):
        encrypted_auth = secure_store.encrypt_secret(clean_auth_header)
        await db.upsert_integration_secret(integration_id, "auth_header", encrypted_auth)
    elif clean_auth_header == "":
        await db.delete_integration_secret(integration_id, "auth_header")

    if clean_webhook_secret and not re.match(r"^\*+$", clean_webhook_secret):
        encrypted_secret = secure_store.encrypt_secret(clean_webhook_secret)
        await db.upsert_integration_secret(integration_id, "webhook_secret", encrypted_secret)
    elif clean_webhook_secret == "":
        await db.delete_integration_secret(integration_id, "webhook_secret")

    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=integrations&saved=1",
        status_code=302,
    )


@router.post("/bots/{bot_id}/integrations/external-agent")
async def client_external_agent_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    handle_inbound: str | None = Form(None),
    webhook_url: str = Form(""),
    auth_header: str = Form(""),
    return_url: str = Form(""),
    webhook_secret: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    clean_webhook_url = webhook_url.strip()
    clean_return_url = return_url.strip()
    clean_auth_header = auth_header.strip()
    clean_webhook_secret = webhook_secret.strip()

    is_enabled = (enabled == "on" or enabled == "true")
    is_handle_inbound = (handle_inbound == "on" or handle_inbound == "true")

    config_data = {
        "webhook_url": clean_webhook_url,
        "return_url": clean_return_url,
        "handle_inbound": is_handle_inbound,
    }

    integration = await db.get_bot_integration_by_type(bot_id, "external_agent")

    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="external_agent",
            name="Agente Externo (POS / Bot Propio)",
            config_data=config_data,
            enabled=is_enabled,
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="external_agent",
            name="Agente Externo (POS / Bot Propio)",
            config_data=config_data,
            enabled=is_enabled,
        )

    if clean_auth_header and not re.match(r"^\*+$", clean_auth_header):
        encrypted_auth = secure_store.encrypt_secret(clean_auth_header)
        await db.upsert_integration_secret(integration_id, "auth_header", encrypted_auth)
    elif clean_auth_header == "":
        await db.delete_integration_secret(integration_id, "auth_header")

    if clean_webhook_secret and not re.match(r"^\*+$", clean_webhook_secret):
        encrypted_secret = secure_store.encrypt_secret(clean_webhook_secret)
        await db.upsert_integration_secret(integration_id, "webhook_secret", encrypted_secret)
    elif clean_webhook_secret == "":
        await db.delete_integration_secret(integration_id, "webhook_secret")

    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=integrations&saved=1",
        status_code=302,
    )


@router.post("/bots/{bot_id}/campaigns/grok-permission")
async def client_campaigns_toggle_grok_permission(
    request: Request,
    bot_id: int,
    allow_campaigns: str | None = Form(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    integration = await db.get_bot_integration_by_type(bot_id, "grok_bot")
    if not integration:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err_grok_not_configured",
            status_code=302,
        )

    is_allowed = (allow_campaigns == "on" or allow_campaigns == "true")
    cfg = dict(integration.get("config") or {})
    cfg["allow_campaigns"] = is_allowed

    await db.update_bot_integration(
        bot_id=bot_id,
        integration_id=int(integration["id"]),
        integration_type="grok_bot",
        name=integration.get("name") or "Grok Bot",
        config_data=cfg,
        enabled=True if is_allowed else integration.get("enabled", False),
    )
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=campaigns&saved=grok_perm_updated",
        status_code=302,
    )



@router.post("/bots/{bot_id}/integrations/github")
async def client_github_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    mode: str = Form("humanio_managed"),
    owner: str = Form(""),
    repo: str = Form(""),
    branch: str = Form("main"),
    base_path: str = Form("clients/{client_slug}"),
    prompt_path: str = Form("prompts/master.md"),
    constitution_path: str = Form("docs/pbd/constitucion.md"),
    knowledge_path: str = Form("docs/pbd"),
    sync_direction: str = Form("panel_to_github"),
    github_token: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    config_data = _github_config_from_form(
        mode,
        owner,
        repo,
        branch,
        base_path,
        prompt_path,
        constitution_path,
        knowledge_path,
        sync_direction,
    )
    integration = await db.get_bot_integration_by_type(bot_id, "github_repository")
    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="github_repository",
            name=integration["name"],
            config_data=config_data,
            enabled=enabled == "on",
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="github_repository",
            name="GitHub documental",
            config_data=config_data,
            enabled=enabled == "on",
        )

    clean_token = github_token.strip()
    if clean_token and not re.match(r"^\*+$", clean_token):
        await db.upsert_integration_secret(
            integration_id,
            "github_token",
            secure_store.encrypt_secret(clean_token),
        )

    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=github&saved=1", status_code=302)


@router.post("/bots/{bot_id}/gateway")
async def client_gateway_save(
    request: Request,
    bot_id: int,
    gateway_enabled: str | None = Form(None),
    webhook_url: str = Form(""),
    preset: str = Form("grok_bot"),
    allow_campaigns: str | None = Form(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    is_on = str(gateway_enabled or "").strip().lower() in {"on", "true", "1", "yes"}
    if not is_on:
        await routing_v2.disable_gateway_mode(bot_id)
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=gateway&saved=1", status_code=302)
    try:
        result = await routing_v2.save_gateway_config(
            bot_id,
            webhook_url=webhook_url,
            preset=preset,
            allow_campaigns=str(allow_campaigns or "").strip().lower() in {"on", "true", "1", "yes"},
        )
    except ValueError as exc:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=gateway&saved=err_{quote(str(exc))}",
            status_code=302,
        )
    if result.get("keys_generated"):
        request.session[f"_gateway_keys_{bot_id}"] = {
            "reply_api_key": result.get("reply_api_key"),
            "hmac_secret": result.get("hmac_secret"),
        }
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=gateway&saved=1", status_code=302)


@router.post("/bots/{bot_id}/gateway/rotate-keys")
async def client_gateway_rotate_keys(request: Request, bot_id: int):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    try:
        result = await routing_v2.rotate_gateway_keys(bot_id)
    except ValueError as exc:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=gateway&saved=err_{quote(str(exc))}",
            status_code=302,
        )
    request.session[f"_gateway_keys_{bot_id}"] = {
        "reply_api_key": result.get("reply_api_key"),
        "hmac_secret": result.get("hmac_secret"),
    }
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=gateway&saved=1", status_code=302)

@router.post("/bots/{bot_id}/integrations/routing")
async def client_routing_rules_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    forward_all: str | None = Form(None),
    webhook_url: str = Form(""),
    phone_numbers: str = Form(""),
    save_history: str | None = Form(None),
    webhook_auth_token: str = Form(""),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    clean_webhook_url = webhook_url.strip()
    
    # Process and clean phone numbers list
    phones_list = []
    for p in re.split(r"[,\r\n]+", phone_numbers):
        p_clean = re.sub(r"[^\d]", "", p)
        if p_clean:
            phones_list.append(p_clean)
            
    is_enabled = (enabled == "on" or enabled == "true")
    is_forward_all = (forward_all == "on" or forward_all == "true")
    is_save_history = (save_history == "on" or save_history == "true")
    
    # Structure config data (store at root and in rules for compatibility)
    config_data = {
        "forward_all": is_forward_all,
        "webhook_url": clean_webhook_url,
        "phone_numbers": phones_list,
        "save_history": is_save_history,
        "rules": [
            {
                "name": "Filtro de Omisión y Desvío",
                "filter_type": "phone_whitelist",
                "phone_numbers": phones_list,
                "action": "forward_and_bypass",
                "webhook_url": clean_webhook_url,
                "save_history": is_save_history,
                "forward_all": is_forward_all
            }
        ]
    }
    
    # Find existing integration
    integration = await db.get_bot_integration_by_type(bot_id, "routing_rules")
    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="routing_rules",
            name="Enrutamiento Externo",
            config_data=config_data,
            enabled=is_enabled
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="routing_rules",
            name="Enrutamiento Externo",
            config_data=config_data,
            enabled=is_enabled
        )
        
    # Save auth token if submitted
    clean_token = webhook_auth_token.strip()
    if clean_token and not re.match(r"^\*+$", clean_token):
        encrypted_token = secure_store.encrypt_secret(clean_token)
        await db.upsert_integration_secret(integration_id, "webhook_auth_token", encrypted_token)
    elif not clean_token:
        # If token is empty, remove secret
        await db.delete_integration_secret(integration_id, "webhook_auth_token")
        
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)


@router.post("/bots/{bot_id}/integrations/easybroker")
async def client_easybroker_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    api_key: str = Form(""),
    auto_sync: str | None = Form(None),
    lead_forwarding: str | None = Form(None),
    sync_interval_hours: int = Form(12),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    clean_key = api_key.strip()
    is_enabled = enabled == "on"
    should_auto_sync = auto_sync == "on"
    should_lead_forward = lead_forwarding == "on"
    interval_hours = max(1, int(sync_interval_hours or 12))

    integration = await db.get_bot_integration_by_type(bot_id, "easybroker")
    existing_cfg = (integration.get("config") or {}) if integration else {}

    config_data = {
        **existing_cfg,
        "auto_sync": should_auto_sync,
        "lead_forwarding": should_lead_forward,
        "sync_interval_hours": interval_hours,
    }

    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="easybroker",
            name="Easybroker",
            config_data=config_data,
            enabled=is_enabled,
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="easybroker",
            name="Easybroker",
            config_data=config_data,
            enabled=is_enabled,
        )

    if clean_key and not re.match(r"^\*+$", clean_key):
        encrypted_key = secure_store.encrypt_secret(clean_key)
        await db.upsert_integration_secret(integration_id, "api_key", encrypted_key)

        if is_enabled and should_auto_sync:
            from app import easybroker_client
            try:
                await easybroker_client.sync_properties_to_bot_knowledge(bot_id, clean_key)
            except Exception as exc:
                log.warning("Fallo en sync inicial de Easybroker: %s", exc)

    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)


@router.post("/bots/{bot_id}/integrations/easybroker/sync")
async def client_easybroker_sync_now(
    request: Request,
    bot_id: int,
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    integration = await db.get_active_bot_integration(bot_id, "easybroker")
    if not integration:
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&error=easybroker_not_active", status_code=302)

    enc_secrets = await db.get_integration_secret_values(int(integration["id"]))
    api_key = secure_store.decrypt_secret(enc_secrets.get("api_key") or "")
    if not api_key:
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&error=missing_api_key", status_code=302)

    from app import easybroker_client
    try:
        await easybroker_client.sync_properties_to_bot_knowledge(bot_id, api_key)
    except Exception as exc:
        log.warning("Fallo en sincronización manual de Easybroker: %s", exc)

    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&synced=1", status_code=302)


@router.post("/bots/{bot_id}/integrations/google_drive")
async def client_google_drive_save(
    request: Request,
    bot_id: int,
    enabled: str | None = Form(None),
    folder_id: str = Form(""),
    service_account_json: str = Form(""),
    auto_sync: str | None = Form(None),
    sync_interval_hours: int = Form(12),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    clean_folder = folder_id.strip()
    clean_sa = service_account_json.strip()
    is_enabled = enabled == "on"
    should_auto_sync = auto_sync == "on"
    interval_hours = max(1, int(sync_interval_hours or 12))

    integration = await db.get_bot_integration_by_type(bot_id, "google_drive")
    existing_cfg = (integration.get("config") or {}) if integration else {}

    config_data = {
        **existing_cfg,
        "folder_id": clean_folder,
        "auto_sync": should_auto_sync,
        "sync_interval_hours": interval_hours,
    }

    if integration:
        integration_id = int(integration["id"])
        await db.update_bot_integration(
            bot_id=bot_id,
            integration_id=integration_id,
            integration_type="google_drive",
            name="Google Drive",
            config_data=config_data,
            enabled=is_enabled,
        )
    else:
        integration_id = await db.create_bot_integration(
            bot_id=bot_id,
            integration_type="google_drive",
            name="Google Drive",
            config_data=config_data,
            enabled=is_enabled,
        )

    if clean_sa and not re.match(r"^\*+$", clean_sa):
        encrypted_sa = secure_store.encrypt_secret(clean_sa)
        await db.upsert_integration_secret(integration_id, "service_account_json", encrypted_sa)

        if is_enabled and clean_folder:
            from app import google_drive_client
            try:
                await google_drive_client.sync_google_drive_to_bot_knowledge(bot_id, clean_folder, clean_sa)
            except Exception as exc:
                log.warning("Fallo en sync inicial de Google Drive: %s", exc)

    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)


@router.post("/bots/{bot_id}/integrations/google_drive/sync")
async def client_google_drive_sync_now(
    request: Request,
    bot_id: int,
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)

    integration = await db.get_active_bot_integration(bot_id, "google_drive")
    if not integration:
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&error=google_drive_not_active", status_code=302)

    enc_secrets = await db.get_integration_secret_values(int(integration["id"]))
    sa_json = secure_store.decrypt_secret(enc_secrets.get("service_account_json") or "")
    if not sa_json:
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&error=missing_service_account", status_code=302)

    folder_id = (integration.get("config") or {}).get("folder_id", "")
    if not folder_id:
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&error=missing_folder_id", status_code=302)

    from app import google_drive_client
    try:
        await google_drive_client.sync_google_drive_to_bot_knowledge(bot_id, folder_id, sa_json)
    except Exception as exc:
        log.warning("Fallo en sincronización manual de Google Drive: %s", exc)

    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&synced=1", status_code=302)



@router.post("/bots/{bot_id}/skills/templates/install")
async def client_install_bot_skill_template(
    request: Request,
    bot_id: int,
    template_key: str = Form(...),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    from app.skill_templates import SKILL_TEMPLATES
    if template_key not in SKILL_TEMPLATES:
        raise HTTPException(status_code=404, detail="Plantilla no encontrada")
    
    tpl = SKILL_TEMPLATES[template_key]
    await db.upsert_bot_skill(
        bot_id=bot_id,
        skill_type=tpl["skill_type"],
        enabled=True,
        config_data=tpl["config"],
    )
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=integrations&saved=1", status_code=302)

@router.post("/bots/{bot_id}/crm/{wa_id}/status")
async def client_crm_update_status(
    request: Request,
    bot_id: int,
    wa_id: str,
    status: str = Form(...),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    if status not in ("en_progreso", "calificado", "descalificado"):
        raise HTTPException(400, "Estado inválido")
    
    # Verify the lead belongs to this bot
    lead = await db.get_lead(wa_id, bot_id=bot_id)
    if not lead:
        raise HTTPException(404, "Lead no encontrado o no pertenece a este bot")
        
    await db.update_lead_status(
        wa_id,
        status,
        disqualify_reason="Movido manualmente desde panel cliente" if status == "descalificado" else None,
        bot_id=bot_id,
    )
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=crm&status={status}", status_code=302)


@router.post("/bots/{bot_id}/whatsapp/templates")
async def client_whatsapp_templates_submit(
    request: Request,
    bot_id: int,
    name: str = Form(...),
    language: str = Form("es_MX"),
    category: str = Form("UTILITY"),
    body_text: str = Form(...),
    examples: list[str] = Form(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    if not body_text or not body_text.strip():
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=templates&saved=err_El%20cuerpo%20de%20la%20plantilla%20no%20puede%20estar%20vac%C3%ADo.", status_code=302)
    try:
        await meta_provider.create_message_template(
            bot_id, name, language, category, body_text, examples=examples
        )
    except Exception as exc:
        log.error(f"Error al crear plantilla desde panel de cliente: {exc}")
        import urllib.parse
        safe_msg = urllib.parse.quote(str(exc))
        return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=templates&saved=err_{safe_msg}", status_code=302)
    return RedirectResponse(f"/client/app?bot_id={bot_id}&tab=templates&saved=1", status_code=302)


# --- CONTACTS FILE PARSING & IMPORT HELPERS ---

def _read_text_file_lines(file_path: str) -> tuple[list[str], str]:
    """Lee un archivo de texto probando codificaciones comunes (utf-8-sig, utf-8, latin-1, cp1252)."""
    encodings = ("utf-8-sig", "utf-8", "latin-1", "cp1252")
    for enc in encodings:
        try:
            with open(file_path, "r", encoding=enc) as f:
                content = f.read()
                return content.splitlines(), enc
        except UnicodeDecodeError:
            continue
    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        return f.read().splitlines(), "utf-8"


def _detect_csv_delimiter(sample_lines: list[str]) -> str:
    """Detecta el delimitador de CSV más probable (coma, punto y coma o tabulación)."""
    if not sample_lines:
        return ","
    sample = "\n".join(sample_lines[:15])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except Exception:
        semis = sample.count(";")
        commas = sample.count(",")
        tabs = sample.count("\t")
        if semis > commas and semis > tabs:
            return ";"
        if tabs > commas and tabs > semis:
            return "\t"
        return ","


def extract_headers_from_file(file_path: str) -> list[str]:
    _, ext = os.path.splitext(file_path.lower())
    try:
        if ext == ".csv":
            lines, _ = _read_text_file_lines(file_path)
            if not lines:
                return []
            delim = _detect_csv_delimiter(lines)
            reader = csv.reader(lines, delimiter=delim)
            headers = next(reader, None)
            if not headers:
                return []
            return [str(h).strip() if str(h).strip() else f"Columna {i+1}" for i, h in enumerate(headers)]
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            sheet = wb.active
            for row in sheet.iter_rows(max_row=1, values_only=True):
                if not row:
                    return []
                return [str(cell).strip() if cell is not None and str(cell).strip() else f"Columna {i+1}" for i, cell in enumerate(row)]
    except Exception as exc:
        log.error(f"Error reading headers from {file_path}: {exc}")
    return []


def parse_contacts_file(
    file_path: str,
    phone_col_idx: int,
    name_col_idx: int | None = None,
    business_col_idx: int | None = None,
    tags_col_idx: int | None = None,
) -> list[dict]:
    contacts = []
    _, ext = os.path.splitext(file_path.lower())
    try:
        if ext == ".csv":
            lines, _ = _read_text_file_lines(file_path)
            if not lines:
                return []
            delim = _detect_csv_delimiter(lines)
            reader = csv.reader(lines, delimiter=delim)
            next(reader, None)  # Skip header
            for row in reader:
                if not row or len(row) <= phone_col_idx:
                    continue
                phone = str(row[phone_col_idx] or "").strip()
                if not phone:
                    continue
                name = str(row[name_col_idx]).strip() if (name_col_idx is not None and len(row) > name_col_idx and row[name_col_idx] is not None) else None
                business = str(row[business_col_idx]).strip() if (business_col_idx is not None and len(row) > business_col_idx and row[business_col_idx] is not None) else None
                tags = str(row[tags_col_idx]).strip() if (tags_col_idx is not None and len(row) > tags_col_idx and row[tags_col_idx] is not None) else None
                contacts.append({
                    "wa_id": phone,
                    "name": name,
                    "business": business,
                    "tags": tags,
                })
        elif ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, data_only=True)
            sheet = wb.active
            first = True
            for row in sheet.iter_rows(values_only=True):
                if first:
                    first = False
                    continue
                if not row or len(row) <= phone_col_idx:
                    continue
                raw_phone = row[phone_col_idx]
                if isinstance(raw_phone, float) and raw_phone.is_integer():
                    phone = str(int(raw_phone))
                else:
                    phone = str(raw_phone or "").strip()
                if not phone:
                    continue
                name = str(row[name_col_idx]).strip() if (name_col_idx is not None and len(row) > name_col_idx and row[name_col_idx] is not None) else None
                business = str(row[business_col_idx]).strip() if (business_col_idx is not None and len(row) > business_col_idx and row[business_col_idx] is not None) else None
                tags = str(row[tags_col_idx]).strip() if (tags_col_idx is not None and len(row) > tags_col_idx and row[tags_col_idx] is not None) else None
                contacts.append({
                    "wa_id": phone,
                    "name": name,
                    "business": business,
                    "tags": tags,
                })
    except Exception as exc:
        log.error(f"Error parsing contacts file {file_path}: {exc}")
    return contacts


# --- CONTACTS & CAMPAIGNS ENDPOINTS ---

@router.post("/bots/{bot_id}/contacts/upload")
async def client_contacts_upload(
    request: Request,
    bot_id: int,
    file: UploadFile = File(...),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    _, ext = os.path.splitext(file.filename.lower())
    if ext not in (".csv", ".xlsx"):
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err_ext", status_code=302
        )
        
    # Ensure tmp directory exists inside workspace
    tmp_dir = os.path.join(os.getcwd(), "tmp", "uploads")
    os.makedirs(tmp_dir, exist_ok=True)
    
    # Save the file with a unique name
    file_token = f"{uuid.uuid4()}{ext}"
    file_path = os.path.join(tmp_dir, file_token)
    try:
        await file.seek(0)
        with open(file_path, "wb") as f:
            content = await file.read()
            if len(content) > config.CONTACTS_UPLOAD_MAX_BYTES:
                return RedirectResponse(
                    f"/client/app?bot_id={bot_id}&tab=contacts&saved=err_file_too_large",
                    status_code=302,
                )
            f.write(content)
    except Exception as exc:
        log.error(f"Error saving uploaded contacts file: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err", status_code=302
        )
        
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=contacts&map_file={file_token}", status_code=302
    )


@router.post("/bots/{bot_id}/contacts/import")
async def client_contacts_confirm_import(
    request: Request,
    bot_id: int,
    file_token: str = Form(...),
    phone_col: int = Form(...),
    name_col: int = Form(-1),
    business_col: int = Form(-1),
    tags_col: int = Form(-1),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    tmp_dir = os.path.join(os.getcwd(), "tmp", "uploads")
    file_path = os.path.join(tmp_dir, file_token)
    if not os.path.exists(file_path):
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err_file_expired", status_code=302
        )
        
    n_col = None if name_col < 0 else name_col
    b_col = None if business_col < 0 else business_col
    t_col = None if tags_col < 0 else tags_col
    
    parsed = parse_contacts_file(
        file_path,
        phone_col_idx=phone_col,
        name_col_idx=n_col,
        business_col_idx=b_col,
        tags_col_idx=t_col,
    )
    
    success_count = 0
    for c in parsed:
        wa_id = "".join(filter(str.isdigit, c["wa_id"]))
        if wa_id:
            try:
                await db.upsert_contact(
                    bot_id,
                    wa_id=wa_id,
                    name=c.get("name"),
                    business=c.get("business"),
                    tags=c.get("tags"),
                )
                success_count += 1
            except Exception as exc:
                log.error(f"Error importing contact {wa_id}: {exc}")
                
    # Delete temporary file
    try:
        os.remove(file_path)
    except Exception as exc:
        log.error(f"Error removing temporary file {file_path}: {exc}")
        
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=contacts&imported={success_count}", status_code=302
    )


@router.post("/bots/{bot_id}/contacts/create-manual")
async def client_contacts_create_manual(
    request: Request,
    bot_id: int,
    name: str = Form(...),
    wa_id: str = Form(...),
    business: str = Form(None),
    tags: str = Form(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    clean_wa = "".join(filter(str.isdigit, wa_id))
    if not clean_wa:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err_num", status_code=302
        )
        
    try:
        await db.upsert_contact(
            bot_id,
            wa_id=clean_wa,
            name=name.strip() if name else None,
            business=business.strip() if business else None,
            tags=tags.strip() if tags else None,
        )
    except Exception as exc:
        log.error(f"Error creating contact manually: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err", status_code=302
        )
        
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=contacts&saved=1", status_code=302
    )


@router.post("/bots/{bot_id}/contacts/delete")
async def client_contacts_delete(
    request: Request,
    bot_id: int,
    selected_contacts: list[str] = Form(...),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    try:
        await db.delete_contacts(bot_id, selected_contacts)
    except Exception as exc:
        log.error(f"Error deleting contacts: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=contacts&saved=err", status_code=302
        )
        
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=contacts&deleted={len(selected_contacts)}", status_code=302
    )


async def process_broadcast_queue(broadcast_id: int, bot_id: int) -> None:
    """Procesa en segundo plano los envíos individuales de una campaña masiva."""
    log.info(f"Iniciando procesamiento de campaña masiva {broadcast_id} para bot {bot_id}...")
    try:
        # Actualizar campaña a estado 'running'
        await db.update_broadcast_status(broadcast_id, "running")
        
        # Obtener los detalles de la campaña
        broadcast = await db.get_broadcast(broadcast_id, bot_id)
        if not broadcast:
            log.error(f"Campaña {broadcast_id} no encontrada en base de datos.")
            return
            
        template_name = broadcast["template_name"]
        lang_code = broadcast["language_code"]
        mappings = json.loads(broadcast["variable_mappings"]) if isinstance(broadcast.get("variable_mappings"), str) else (broadcast.get("variable_mappings") or [])
        header_type = broadcast.get("header_type")
        header_media_url = broadcast.get("header_media_url")
        
        while True:
            # Obtener lote de 50 destinatarios pendientes
            recipients = await db.get_pending_broadcast_recipients(broadcast_id, limit=50)
            if not recipients:
                break
                
            for r in recipients:
                recipient_id = int(r["id"])
                wa_id = r["wa_id"]
                if await db.is_conversation_handoff_active(bot_id, wa_id):
                    log.info(
                        "Campaña omitida por relevo humano: broadcast_id=%s bot_id=%s recipient_id=%s",
                        broadcast_id, bot_id, recipient_id,
                    )
                    await db.update_broadcast_recipient_status(recipient_id, "skipped_human_handoff")
                    continue
                
                # Resolver variables para este destinatario específico
                resolved_params = []
                for m in mappings:
                    m_type = m.get("type")
                    m_val = m.get("value")
                    
                    if m_type == "fixed":
                        resolved_params.append(m_val or "")
                    elif m_type == "name":
                        resolved_params.append(r.get("contact_name") or "")
                    elif m_type == "business":
                        resolved_params.append(r.get("contact_business") or "")
                    elif m_type == "wa_id":
                        resolved_params.append(wa_id)
                    else:
                        resolved_params.append("")
                        
                # Llamar API de Meta
                try:
                    if await db.is_conversation_handoff_active(bot_id, wa_id):
                        log.info(
                            "Campaña cancelada antes de enviar por relevo humano: broadcast_id=%s bot_id=%s recipient_id=%s",
                            broadcast_id, bot_id, recipient_id,
                        )
                        await db.update_broadcast_recipient_status(recipient_id, "skipped_human_handoff")
                        continue
                    send_res = await meta_provider.send_template_message(
                        bot_id=bot_id,
                        to_wa_id=wa_id,
                        template_name=template_name,
                        language_code=lang_code,
                        parameters=resolved_params,
                        header_type=header_type,
                        header_media_url=header_media_url,
                    )
                    wamid = send_res.get("wamid") if isinstance(send_res, dict) else None
                    await db.update_broadcast_recipient_status(
                        recipient_id,
                        "accepted",
                        wamid=wamid,
                    )
                except Exception as exc:
                    log.error(f"Error al enviar mensaje de campaña a {wa_id}: {exc}")
                    await db.update_broadcast_recipient_status(recipient_id, "failed", error_message=str(exc))
                    
                await asyncio.sleep(0.1)
                
        # Finalizar campaña: verificar si todos fallaron o si hubo envíos exitosos
        final_b = await db.get_broadcast(broadcast_id, bot_id)
        if final_b and (final_b.get("accepted_count", 0) == 0 and final_b.get("sent_count", 0) == 0) and final_b.get("failed_count", 0) > 0:
            await db.update_broadcast_status(broadcast_id, "failed")
            log.info(f"Procesamiento de campaña {broadcast_id} finalizado con fallos totales (failed_count={final_b.get('failed_count')}).")
        else:
            await db.update_broadcast_status(broadcast_id, "completed")
            log.info(f"Procesamiento de campaña {broadcast_id} completado con éxito.")
    except Exception as exc:
        log.error(f"Error en worker de campaña masiva {broadcast_id}: {exc}")
        await db.update_broadcast_status(broadcast_id, "failed", last_error=str(exc))


def _clean_form_str(v: Any, default: str | None = None) -> str | None:
    if v is None or hasattr(v, "default"):
        return default
    s = str(v).strip()
    return s if s else default


@router.post("/bots/{bot_id}/campaigns/create")
async def client_campaigns_create(
    request: Request,
    bot_id: int,
    background_tasks: BackgroundTasks,
    campaign_name: str = Form(...),
    template_name: str = Form(...),
    language_code: str = Form("es_MX"),
    recipients_option: str = Form("selected"), # "selected" o "all"
    selected_wa_ids: str = Form(""),
    send_time_option: str = Form("immediate"), # "immediate" o "scheduled"
    scheduled_at: str = Form(None),
    vars_count: int = Form(0),
    confirm_send: str = Form(""),
    header_type: str = Form(None),
    header_media_url: str = Form(None),
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    recipients_list = []
    try:
        if recipients_option == "all":
            contacts = await db.list_contacts(bot_id, limit=10000)
            recipients_list = [
                {"wa_id": c["wa_id"], "name": c.get("name"), "business": c.get("business")}
                for c in contacts
            ]
        else:
            clean_ids = [w.strip() for w in selected_wa_ids.split(",") if w.strip()]
            contacts = await db.list_contacts(bot_id, limit=10000)
            contacts_map = {c["wa_id"]: c for c in contacts}
            for wa in clean_ids:
                c = contacts_map.get(wa) or {}
                recipients_list.append({
                    "wa_id": wa,
                    "name": c.get("name"),
                    "business": c.get("business"),
                })
    except Exception as exc:
        log.error(f"Error resolving campaign recipients: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err", status_code=302
        )
        
    if not recipients_list:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err_no_recipients", status_code=302
        )
    if confirm_send.strip().upper() != "CONFIRMAR":
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err_confirm", status_code=302
        )
    if len(recipients_list) > config.CAMPAIGN_MAX_RECIPIENTS:
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err_campaign_limit", status_code=302
        )
        
    variable_mappings = []
    form_data = await request.form()
    for i in range(1, vars_count + 1):
        map_type = form_data.get(f"var_map_type_{i}") or "fixed"
        map_value = form_data.get(f"var_map_value_{i}") or ""
        variable_mappings.append({
            "var_idx": i,
            "type": map_type,
            "value": map_value if map_type == "fixed" else "",
        })
        
    # Check if scheduled for future
    parsed_scheduled_at = None
    is_future_scheduled = False
    if send_time_option == "scheduled" and scheduled_at:
        try:
            # Parses datetime-local format: YYYY-MM-DDTHH:MM
            dt = datetime.fromisoformat(scheduled_at.strip())
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            parsed_scheduled_at = dt
            if dt > datetime.now(timezone.utc):
                is_future_scheduled = True
        except Exception as exc:
            log.warning(f"No se pudo parsear scheduled_at '{scheduled_at}': {exc}")
            
    try:
        clean_header_type = _clean_form_str(header_type)
        if clean_header_type:
            clean_header_type = clean_header_type.lower()
        clean_header_url = _clean_form_str(header_media_url)
        broadcast_kwargs = {
            "bot_id": bot_id,
            "name": campaign_name.strip(),
            "template_name": template_name,
            "language_code": language_code,
            "variable_mappings": variable_mappings,
            "recipients": recipients_list,
            "header_type": clean_header_type,
            "header_media_url": clean_header_url,
        }
        if parsed_scheduled_at is not None:
            broadcast_kwargs["scheduled_at"] = parsed_scheduled_at
        broadcast_id = await db.create_broadcast(**broadcast_kwargs)
    except Exception as exc:
        log.error(f"Error creating broadcast record: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err", status_code=302
        )
        
    if not is_future_scheduled:
        background_tasks.add_task(process_broadcast_queue, broadcast_id, bot_id)
    
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=campaigns&saved=1", status_code=302
    )


@router.get("/bots/{bot_id}/campaigns/{broadcast_id}/recipients", response_class=JSONResponse)
async def client_get_campaign_recipients(
    request: Request,
    bot_id: int,
    broadcast_id: int,
):
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    b = await db.get_broadcast(broadcast_id, bot_id)
    if not b:
        raise HTTPException(status_code=404, detail="Campaña no encontrada")
    recipients = await db.list_broadcast_recipients(broadcast_id, limit=1000)
    return JSONResponse({
        "campaign": {
            "id": b["id"],
            "name": b["name"],
            "template_name": b["template_name"],
            "total_recipients": b["total_recipients"],
            "accepted_count": b.get("accepted_count", 0) or b.get("sent_count", 0),
            "delivered_count": b.get("delivered_count", 0),
            "read_count": b.get("read_count", 0),
            "sent_count": b.get("sent_count", 0),
            "failed_count": b.get("failed_count", 0),
        },
        "recipients": [
            {
                "id": r["id"],
                "wa_id": r["wa_id"],
                "contact_name": r.get("contact_name") or "",
                "status": r.get("status") or "pending",
                "wamid": r.get("wamid") or "",
                "error_message": r.get("error_message") or "",
                "error_data": r.get("error_data"),
                "sent_at": _fmt_dt(r.get("sent_at")) if r.get("sent_at") else "",
                "delivered_at": _fmt_dt(r.get("delivered_at")) if r.get("delivered_at") else "",
                "read_at": _fmt_dt(r.get("read_at")) if r.get("read_at") else "",
                "status_timestamp": _fmt_dt(r.get("status_timestamp")) if r.get("status_timestamp") else "",
            }
            for r in recipients
        ],
    })


@router.post("/bots/{bot_id}/triggers/create")
async def client_trigger_create(
    request: Request,
    bot_id: int,
    trigger_name: str = Form(...),
    trigger_type: str = Form(...),
    template_name: str = Form(...),
    language_code: str = Form("es_MX"),
    inactivity_hours: int = Form(24),
    crm_status: str = Form(""),
    scheduled_datetime: str = Form(None),
    daily_time: str = Form("09:00"),
    weekly_time: str = Form("09:00"),
    weekly_days: list[str] = Form(None),
    audience_type: str = Form("all"),
    audience_val: str = Form(""),
    vars_count: int = Form(0),
    header_type: str = Form(None),
    header_media_url: str = Form(None),
):
    """Crea una nueva regla de automatización y disparador de plantilla."""
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    
    form_data = await request.form()
    
    def _clean_val(v, default=""):
        if v is None or hasattr(v, "default"):
            return default
        return str(v).strip()
        
    inactivity_hours_val = int(_clean_val(inactivity_hours, "24") or 24)
    crm_status_str = _clean_val(crm_status, "calificado").lower()
    scheduled_datetime_str = _clean_val(scheduled_datetime, "")
    daily_time_str = _clean_val(daily_time, "09:00")
    weekly_time_str = _clean_val(weekly_time, "09:00")
    audience_type_str = _clean_val(audience_type, "all")
    audience_val_str = _clean_val(audience_val, "")

    trigger_config = {}
    if trigger_type == "inactivity_hours":
        trigger_config["inactivity_hours"] = inactivity_hours_val
    elif trigger_type == "crm_status_changed":
        trigger_config["crm_status"] = crm_status_str
    elif trigger_type == "scheduled_date":
        trigger_config["scheduled_datetime"] = scheduled_datetime_str
        trigger_config["audience_type"] = audience_type_str
        trigger_config["audience_val"] = audience_val_str
    elif trigger_type == "recurring_daily":
        trigger_config["time_of_day"] = daily_time_str
        trigger_config["audience_type"] = audience_type_str
        trigger_config["audience_val"] = audience_val_str
    elif trigger_type == "recurring_weekly":
        all_weekly_days = form_data.getlist("weekly_days") if hasattr(form_data, "getlist") else []
        if not all_weekly_days and weekly_days and not hasattr(weekly_days, "default"):
            all_weekly_days = weekly_days if isinstance(weekly_days, list) else [weekly_days]
        if not all_weekly_days:
            all_weekly_days = ["mon"]
        trigger_config["days_of_week"] = [str(d).strip().lower() for d in all_weekly_days]
        trigger_config["time_of_day"] = weekly_time_str
        trigger_config["audience_type"] = audience_type_str
        trigger_config["audience_val"] = audience_val_str

    clean_header_type = _clean_form_str(header_type)
    if clean_header_type:
        trigger_config["header_type"] = clean_header_type.lower()
    clean_header_url = _clean_form_str(header_media_url)
    if clean_header_url:
        trigger_config["header_media_url"] = clean_header_url
        
    variable_mappings = []
    vars_count_val = int(_clean_val(vars_count, "0") or 0)
    for i in range(1, vars_count_val + 1):
        map_type = form_data.get(f"var_map_type_{i}") or "fixed"
        map_value = form_data.get(f"var_map_value_{i}") or ""
        variable_mappings.append({
            "var_idx": i,
            "type": map_type,
            "value": map_value if map_type == "fixed" else "",
        })
        
    try:
        await db.create_template_trigger(
            bot_id=bot_id,
            name=trigger_name.strip(),
            trigger_type=trigger_type.strip(),
            trigger_config=trigger_config,
            template_name=template_name.strip(),
            language_code=language_code.strip() or "es_MX",
            variable_mappings=variable_mappings,
            is_active=True,
        )
    except Exception as exc:
        log.error(f"Error creating template trigger: {exc}")
        return RedirectResponse(
            f"/client/app?bot_id={bot_id}&tab=campaigns&saved=err", status_code=302
        )
        
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=campaigns&subtab=triggers&saved=trigger_created", status_code=302
    )


@router.post("/bots/{bot_id}/triggers/{trigger_id}/toggle")
async def client_trigger_toggle(
    request: Request,
    bot_id: int,
    trigger_id: int,
    is_active: bool = Form(...),
):
    """Activa o pausa un disparador de plantilla."""
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    await db.update_template_trigger_status(trigger_id, bot_id, is_active)
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=campaigns&subtab=triggers&saved=1", status_code=302
    )


@router.post("/bots/{bot_id}/triggers/{trigger_id}/delete")
async def client_trigger_delete(
    request: Request,
    bot_id: int,
    trigger_id: int,
):
    """Elimina una regla de automatización."""
    session = _require_client_login(request)
    await _require_bot_editor(session, bot_id)
    await db.delete_template_trigger(trigger_id, bot_id)
    return RedirectResponse(
        f"/client/app?bot_id={bot_id}&tab=campaigns&subtab=triggers&saved=1", status_code=302
    )

def _render_skill_templates(bot_id: int, session: dict) -> str:
    from app.skill_templates import SKILL_TEMPLATES
    html_cards = []
    for key, tpl in SKILL_TEMPLATES.items():
        btn = (
            f'<button class="btn primary-btn" type="submit">Instalar Plantilla</button>'
            if session.get("role") != "client_viewer" else
            '<span class="badge">Solo lectura</span>'
        )
        html_cards.append(
            f"""
            <div class="card" style="border: 1px dashed var(--line-strong); display:flex; flex-direction:column; justify-content:space-between; padding: 20px; box-shadow: none;">
              <div>
                <h3 style="color:var(--primary); margin: 0 0 6px 0; font-family:Outfit; font-size:17px; font-weight:700;">{html.escape(tpl["name"])}</h3>
                <p style="font-size:12.5px; color:var(--muted); line-height:1.45; margin-bottom:14px;">{tpl["description"]}</p>
              </div>
              <form method="post" action="/client/bots/{bot_id}/skills/templates/install" style="margin-top:auto; padding:0;">
                <input type="hidden" name="template_key" value="{html.escape(key)}">
                <div class="actions" style="margin:0; padding:0;">{btn}</div>
              </form>
            </div>
            """
        )
    return "\n".join(html_cards)


def _render_easybroker_card(
    bot_id: int,
    session: dict,
    enabled: bool,
    config_data: dict,
    secrets: dict,
    csrf_token: str,
) -> str:
    key_val = secrets.get("api_key") or ""
    masked_key = "********" if key_val else ""
    key_saved = bool(key_val)
    props_count = config_data.get("properties_count", 0)
    last_synced = config_data.get("last_synced_at", "")
    auto_sync = config_data.get("auto_sync", True)
    leads_forward = config_data.get("lead_forwarding", True)
    sync_interval_hours = int(config_data.get("sync_interval_hours") or 12)
    is_viewer = session.get("role") == "client_viewer"
    disabled_attr = "disabled" if is_viewer else ""
    last_synced_label = last_synced[:19].replace("T", " ") if last_synced else "Nunca"

    opt_1_sel = 'selected' if sync_interval_hours == 1 else ''
    opt_6_sel = 'selected' if sync_interval_hours == 6 else ''
    opt_12_sel = 'selected' if sync_interval_hours == 12 else ''
    opt_24_sel = 'selected' if sync_interval_hours == 24 else ''

    status_badge = (
        '<span class="badge success">Conectado</span>'
        if enabled
        else '<span class="badge warning">Inactivo</span>'
    )
    checked_enabled = "checked" if enabled else ""
    checked_auto_sync = "checked" if auto_sync else ""
    checked_leads = "checked" if leads_forward else ""
    sync_disabled_attr = "disabled" if (is_viewer or not key_saved) else ""

    return f"""
        <div class="card">
          <div class="card-header">
            <h2>Easybroker (Inmobiliaria)</h2>
            <p>Conecta tu cuenta de Easybroker para que el Bot acceda a tu catálogo de propiedades y registre prospectos interesados de forma autónoma.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de Easybroker</span>
            {status_badge}
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/easybroker?csrf_token={html.escape(csrf_token)}">
            <div class="checkbox-group">
              <input type="checkbox" name="enabled" id="easybrokerEnabledToggle" {checked_enabled}>
              <label for="easybrokerEnabledToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar Integración con Easybroker</label>
            </div>
            
            <label>API Key de Easybroker</label>
            <div class="password-wrapper">
              <input type="password" name="api_key" placeholder="Pega tu API Key de Easybroker" autocomplete="new-password" value="{html.escape(key_val)}">
              <button type="button" class="password-toggle" onclick="togglePasswordVisibility(this)">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width: 18px; height: 18px;"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
              </button>
            </div>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Encuéntrala en tu panel de Easybroker > Configuración > Integraciones y API.</span>
            
            <div class="checkbox-group" style="margin-bottom:10px;">
              <input type="checkbox" name="auto_sync" id="easybrokerAutoSyncToggle" {checked_auto_sync}>
              <label for="easybrokerAutoSyncToggle" style="margin:0; font-weight:500; cursor:pointer; font-size:13px;">Sincronizar propiedades en la Base de Conocimiento (RAG)</label>
            </div>
            
            <label>Frecuencia de Actualización Automática</label>
            <select name="sync_interval_hours" style="margin-bottom:14px;">
              <option value="1" {opt_1_sel}>Cada 1 hora</option>
              <option value="6" {opt_6_sel}>Cada 6 horas</option>
              <option value="12" {opt_12_sel}>Cada 12 horas (Recomendado)</option>
              <option value="24" {opt_24_sel}>Cada 24 horas (1 vez al día)</option>
            </select>

            <div class="checkbox-group" style="margin-bottom:16px;">
              <input type="checkbox" name="lead_forwarding" id="easybrokerLeadForwardToggle" {checked_leads}>
              <label for="easybrokerLeadForwardToggle" style="margin:0; font-weight:500; cursor:pointer; font-size:13px;">Registrar prospectos / leads de WhatsApp en Easybroker</label>
            </div>
            
            <div style="background:var(--bg-subtle, #f8fafc); border:1px solid var(--line); border-radius:8px; padding:12px; margin-bottom:16px; font-size:12.5px;">
              <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                <span class="muted-text">Propiedades sincronizadas:</span>
                <strong style="color:var(--ink);">{props_count}</strong>
              </div>
              <div style="display:flex; justify-content:space-between;">
                <span class="muted-text">Última sincronización:</span>
                <span style="color:var(--ink);">{last_synced_label}</span>
              </div>
            </div>
            
            <div style="display:flex; gap:10px; flex-wrap:wrap;">
              <button class="btn primary-btn" type="submit" {disabled_attr}>Guardar Configuración</button>
            </div>
          </form>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/easybroker/sync?csrf_token={html.escape(csrf_token)}" style="margin-top:10px;">
            <button class="btn secondary" type="submit" {sync_disabled_attr} style="width:100%; justify-content:center;">
              🔄 Sincronizar Catálogo Ahora
            </button>
          </form>
        </div>
    """


def _render_google_drive_card(
    bot_id: int,
    session: dict,
    enabled: bool,
    config_data: dict,
    secrets: dict,
    csrf_token: str,
) -> str:
    sa_val = secrets.get("service_account_json") or ""
    masked_sa = "********" if sa_val else ""
    sa_saved = bool(sa_val)
    folder_id = config_data.get("folder_id", "")
    client_email = config_data.get("client_email", "")
    files_count = config_data.get("files_count", 0)
    last_synced = config_data.get("last_synced_at", "")
    auto_sync = config_data.get("auto_sync", True)
    sync_interval_hours = int(config_data.get("sync_interval_hours") or 12)
    is_viewer = session.get("role") == "client_viewer"
    disabled_attr = "disabled" if is_viewer else ""
    last_synced_label = last_synced[:19].replace("T", " ") if last_synced else "Nunca"

    opt_1_sel = 'selected' if sync_interval_hours == 1 else ''
    opt_6_sel = 'selected' if sync_interval_hours == 6 else ''
    opt_12_sel = 'selected' if sync_interval_hours == 12 else ''
    opt_24_sel = 'selected' if sync_interval_hours == 24 else ''

    status_badge = (
        '<span class="badge success">Conectado</span>'
        if enabled
        else '<span class="badge warning">Inactivo</span>'
    )
    checked_enabled = "checked" if enabled else ""
    checked_auto_sync = "checked" if auto_sync else ""
    sync_disabled_attr = "disabled" if (is_viewer or not sa_saved or not folder_id) else ""

    email_hint = (
        f"<div style='margin:10px 0; padding:10px; background:#f0fdf4; border:1px solid #bbf7d0; border-radius:6px; font-size:12px; color:#166534;'>"
        f"<strong>💡 Correo a compartir en Google Drive:</strong><br>"
        f"<code style='user-select:all; display:block; margin-top:4px;'>{html.escape(client_email)}</code>"
        f"<span style='font-size:11px; color:#15803d; display:block; margin-top:2px;'>Comparte tu carpeta de Drive con este correo como <em>Lector</em>.</span>"
        f"</div>"
        if client_email
        else ""
    )

    return f"""
        <div class="card">
          <div class="card-header">
            <h2>Google Drive (Base de Conocimiento)</h2>
            <p>Conecta una carpeta compartida de Google Drive para sincronizar automáticamente documentos, hojas de cálculo, PDFs y manuales con el RAG del Bot.</p>
          </div>
          
          <div style="margin-bottom:14px; display:flex; justify-content:space-between; align-items:center; padding-bottom:8px; border-bottom:1px solid var(--line);">
            <span class="bold-text">Estado de Google Drive</span>
            {status_badge}
          </div>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/google_drive?csrf_token={html.escape(csrf_token)}">
            <div class="checkbox-group">
              <input type="checkbox" name="enabled" id="googleDriveEnabledToggle" {checked_enabled}>
              <label for="googleDriveEnabledToggle" style="margin:0; font-weight:600; cursor:pointer;">Habilitar Sincronización con Google Drive</label>
            </div>
            
            <label>ID o URL de la Carpeta de Google Drive</label>
            <input type="text" name="folder_id" placeholder="Ej. 1aBcDeFgHiJkLmNoP... o URL completa de la carpeta" value="{html.escape(folder_id)}">
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-6px; margin-bottom:12px;">Pega el enlace o el identificador de la carpeta compartida en Google Drive.</span>
            
            <label>Service Account JSON (Credenciales de Google Cloud)</label>
            <textarea name="service_account_json" style="min-height:85px; font-family:monospace; font-size:11px;" placeholder='{{"type": "service_account", "project_id": "...", ...}}'>{html.escape(masked_sa)}</textarea>
            <span class="muted-text" style="font-size:11px; display:block; margin-top:-4px; margin-bottom:8px;">Pega el contenido del archivo JSON de tu Cuenta de Servicio de Google Cloud.</span>
            
            {email_hint}

            <div class="checkbox-group" style="margin-bottom:10px;">
              <input type="checkbox" name="auto_sync" id="googleDriveAutoSyncToggle" {checked_auto_sync}>
              <label for="googleDriveAutoSyncToggle" style="margin:0; font-weight:500; cursor:pointer; font-size:13px;">Auto-sincronizar cambios periódicamente en la Base de Conocimiento</label>
            </div>
            
            <label>Frecuencia de Actualización Automática</label>
            <select name="sync_interval_hours" style="margin-bottom:14px;">
              <option value="1" {opt_1_sel}>Cada 1 hora</option>
              <option value="6" {opt_6_sel}>Cada 6 horas</option>
              <option value="12" {opt_12_sel}>Cada 12 horas (Recomendado)</option>
              <option value="24" {opt_24_sel}>Cada 24 horas (1 vez al día)</option>
            </select>
            
            <div style="background:var(--bg-subtle, #f8fafc); border:1px solid var(--line); border-radius:8px; padding:12px; margin-bottom:16px; font-size:12.5px;">
              <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                <span class="muted-text">Documentos sincronizados:</span>
                <strong style="color:var(--ink);">{files_count}</strong>
              </div>
              <div style="display:flex; justify-content:space-between;">
                <span class="muted-text">Última sincronización:</span>
                <span style="color:var(--ink);">{last_synced_label}</span>
              </div>
            </div>
            
            <div style="display:flex; gap:10px; flex-wrap:wrap;">
              <button class="btn primary-btn" type="submit" {disabled_attr}>Guardar Configuración</button>
            </div>
          </form>
          
          <form method="post" action="/client/bots/{bot_id}/integrations/google_drive/sync?csrf_token={html.escape(csrf_token)}" style="margin-top:10px;">
            <button class="btn secondary" type="submit" {sync_disabled_attr} style="width:100%; justify-content:center;">
              🔄 Sincronizar Google Drive Ahora
            </button>
          </form>
        </div>
    """
