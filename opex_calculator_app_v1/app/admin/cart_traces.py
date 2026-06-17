"""
app/admin/cart_traces.py
~~~~~~~~~~~~~~~~~~~~~~~~

Admin-only UI for browsing and downloading cart trace logs.

Routes:
    GET  /admin/cart-traces/           -- list all traces, newest first
    GET  /admin/cart-traces/<filename> -- download a specific trace XLSX

Both routes are gated by the same login_required decorator used by the
rest of the admin panel (imported from app.admin.routes).
"""
import os

from flask import Blueprint, render_template_string, send_file, abort

from app.sf.cart_trace import list_traces, safe_resolve, trace_dir
from app.admin.routes import login_required


cart_traces_bp = Blueprint(
    'cart_traces', __name__, url_prefix='/admin/cart-traces'
)


_LIST_TMPL = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Cart Trace Logs &mdash; OpEx Admin</title>
  <style>
    body { font-family: 'Segoe UI', Arial, sans-serif;
           background: #f4f6f9; color: #16325c; margin: 0; padding: 0; }
    header { background: #16325c; color: #fff; padding: 16px 32px;
             display: flex; align-items: center; justify-content: space-between; }
    header h1 { margin: 0; font-size: 20px; }
    header a { color: #fff; text-decoration: none; font-size: 13px;
               opacity: 0.85; }
    header a:hover { opacity: 1; }
    .container { max-width: 1100px; margin: 32px auto; padding: 0 16px; }
    .card { background: #fff; padding: 24px; border-radius: 8px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.08); }
    table { width: 100%; border-collapse: collapse; margin-top: 16px; }
    th, td { padding: 10px 12px; text-align: left;
             border-bottom: 1px solid #e3e7ed; }
    th { background: #ecf0f5; color: #16325c; font-weight: 600;
         font-size: 13px; }
    td { font-size: 14px; }
    tr:hover td { background: #f8fafc; }
    a.btn { display: inline-block; padding: 6px 12px; background: #0070d2;
            color: #fff !important; text-decoration: none;
            border-radius: 4px; font-size: 13px; }
    a.btn:hover { background: #005fb2; }
    .meta { color: #54698d; font-size: 13px; }
    .empty { padding: 32px; text-align: center; color: #54698d; }
    .qnum { font-family: Consolas, monospace; color: #0070d2;
            font-weight: 600; }
  </style>
</head>
<body>
  <header>
    <h1>OpEx Admin &mdash; Cart Trace Logs</h1>
    <a href="/admin/">&larr; Back to Admin Dashboard</a>
  </header>
  <div class="container">
    <div class="card">
      <p class="meta">
        Storage: <code>{{ trace_path }}</code> &nbsp;&middot;&nbsp;
        {{ traces|length }} file{{ '' if traces|length == 1 else 's' }}.
      </p>
      {% if traces %}
      <table>
        <thead>
          <tr>
            <th>Q-Number</th>
            <th>File</th>
            <th>Modified</th>
            <th>Size</th>
            <th>&nbsp;</th>
          </tr>
        </thead>
        <tbody>
          {% for t in traces %}
          <tr>
            <td class="qnum">{{ t.q_number }}</td>
            <td>{{ t.name }}</td>
            <td>{{ t.mtime.strftime('%Y-%m-%d %H:%M:%S') }}</td>
            <td>{{ '{:,.1f} KB'.format(t.size / 1024) }}</td>
            <td><a class="btn" href="{{ t.name }}">Download</a></td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
      {% else %}
      <div class="empty">
        No cart traces found.<br>
        Either no calculations have run yet, or CART_TRACE_ENABLED is off.
      </div>
      {% endif %}
    </div>
  </div>
</body>
</html>
"""


@cart_traces_bp.route('/', methods=['GET'])
@login_required
def list_view():
    traces = list_traces()
    return render_template_string(
        _LIST_TMPL, traces=traces, trace_path=trace_dir()
    )


@cart_traces_bp.route('/<path:filename>', methods=['GET'])
@login_required
def download(filename):
    full = safe_resolve(filename)
    if not full:
        abort(404)
    return send_file(
        full,
        as_attachment=True,
        download_name=os.path.basename(full),
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
