from flask import (Blueprint, render_template, request, redirect,
                   url_for, flash, session)
from functools import wraps
from app import db
from app.models import (
    Instrument, Consumable, ConsumptionRate, SystemConfig,
    A1CProduct, DC1LookupRow, DC1Product, SP50LookupRow,
    GloCyteReagent, SENTiFITProduct, CoagAssay, CoagProtocol,
    CoagProductStability, CoagSettings, AppSettings, CoagReagentConsumable,
    CoagAssayAvailability,
)

admin_bp = Blueprint('admin', __name__, template_folder='templates')


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get('admin_logged_in'):
            return redirect(url_for('admin.login'))
        return f(*args, **kwargs)
    return decorated


@admin_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        from config import Config
        if request.form.get('password') == Config.ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            return redirect(url_for('admin.dashboard'))
        flash('Incorrect password.', 'error')
    return render_template('admin/login.html')


@admin_bp.route('/logout')
def logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('calculator.index'))


@admin_bp.route('/')
@login_required
def dashboard():
    counts = {
        'instruments':        Instrument.query.count(),
        'consumables_hema':   Consumable.query.filter_by(instrument_category='hematology').count(),
        'consumption_rates':  ConsumptionRate.query.count(),
        'system_configs':     SystemConfig.query.count(),
        'a1c_products':       A1CProduct.query.count(),
        'dc1_lookup':         DC1LookupRow.query.count(),
        'sp50_lookup':        SP50LookupRow.query.count(),
        'glocyte_reagents':   GloCyteReagent.query.count(),
        'sentifit_products':  SENTiFITProduct.query.count(),
        'coag_analysers':     Instrument.query.filter_by(instrument_category='coagulation').count(),
        'coag_assays':        CoagAssay.query.count(),
        'coag_products':      Consumable.query.filter_by(instrument_category='coagulation').filter(Consumable.role.isnot(None)).count(),
        'coag_protocols':     CoagProtocol.query.count(),
        'coag_stability':     CoagProductStability.query.count(),
        'coag_rc':            CoagReagentConsumable.query.count(),
        'coag_availability':  CoagAssayAvailability.query.count(),
    }
    return render_template('admin/dashboard.html', counts=counts)


# ── Instruments ───────────────────────────────────────────────────────────────

@admin_bp.route('/instruments')
@login_required
def instruments():
    items = Instrument.query.order_by(Instrument.sort_order).all()
    return render_template('admin/table.html',
        title='Instruments', items=items,
        columns=['code', 'name', 'category', 'active', 'sort_order'],
        edit_route='admin.edit_instrument',
        delete_route='admin.delete_instrument',
        add_route='admin.add_instrument')


@admin_bp.route('/instruments/add', methods=['GET', 'POST'])
@login_required
def add_instrument():
    if request.method == 'POST':
        item = Instrument(
            code=request.form['code'],
            name=request.form['name'],
            category=request.form.get('category', ''),
            active=request.form.get('active') == 'on',
            sort_order=int(request.form.get('sort_order', 0))
        )
        db.session.add(item)
        db.session.commit()
        flash(f'Instrument "{item.name}" added.', 'success')
        return redirect(url_for('admin.instruments'))
    return render_template('admin/form.html', title='Add Instrument', item=None,
        fields=[
            {'name': 'code', 'label': 'Code', 'type': 'text', 'required': True},
            {'name': 'name', 'label': 'Name', 'type': 'text', 'required': True},
            {'name': 'category', 'label': 'Category', 'type': 'text'},
            {'name': 'active', 'label': 'Active', 'type': 'checkbox'},
            {'name': 'sort_order', 'label': 'Sort Order', 'type': 'number'},
        ])


@admin_bp.route('/instruments/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_instrument(id):
    item = Instrument.query.get_or_404(id)
    if request.method == 'POST':
        item.code = request.form['code']
        item.name = request.form['name']
        item.category = request.form.get('category', '')
        item.active = request.form.get('active') == 'on'
        item.sort_order = int(request.form.get('sort_order', 0))
        db.session.commit()
        flash(f'Instrument "{item.name}" updated.', 'success')
        return redirect(url_for('admin.instruments'))
    return render_template('admin/form.html', title='Edit Instrument', item=item,
        fields=[
            {'name': 'code', 'label': 'Code', 'type': 'text', 'required': True, 'value': item.code},
            {'name': 'name', 'label': 'Name', 'type': 'text', 'required': True, 'value': item.name},
            {'name': 'category', 'label': 'Category', 'type': 'text', 'value': item.category},
            {'name': 'active', 'label': 'Active', 'type': 'checkbox', 'value': item.active},
            {'name': 'sort_order', 'label': 'Sort Order', 'type': 'number', 'value': item.sort_order},
        ])


@admin_bp.route('/instruments/<int:id>/delete', methods=['POST'])
@login_required
def delete_instrument(id):
    item = Instrument.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash(f'Instrument deleted.', 'success')
    return redirect(url_for('admin.instruments'))


# ── Instrument Packs (generic — all families) ─────────────────────────────────

@admin_bp.route('/instrument-packs')
@login_required
def instrument_packs():
    from flask import redirect
    return redirect(url_for('admin.consumables', category='hematology'))


@admin_bp.route('/consumables')
@login_required
def consumables():
    category = request.args.get('category', 'hematology')
    family   = request.args.get('family', '')
    ctype    = request.args.get('ctype', '')
    q = Consumable.query.filter_by(instrument_category=category)
    if family: q = q.filter_by(instrument_family=family)
    if ctype:  q = q.filter_by(consumable_type=ctype)
    items    = q.order_by(Consumable.instrument_family, Consumable.sort_order).all()
    families = [r[0] for r in db.session.query(Consumable.instrument_family).filter_by(instrument_category=category).distinct().order_by(Consumable.instrument_family)]
    ctypes   = [r[0] for r in db.session.query(Consumable.consumable_type).filter_by(instrument_category=category).distinct().order_by(Consumable.consumable_type)]
    return render_template('admin/consumables.html', items=items, category=category,
                           families=families, ctypes=ctypes,
                           selected_family=family, selected_ctype=ctype)


@admin_bp.route('/consumables/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_consumable(id):
    item = Consumable.query.get_or_404(id)
    if request.method == 'POST':
        item.product_name     = request.form.get('product_name', '').strip()
        item.sku              = request.form.get('sku', '').strip() or None
        item.mat_number       = request.form.get('mat_number', '').strip() or None
        item.consumable_type  = request.form.get('consumable_type', item.consumable_type)
        # Volume model fields
        item.pack_volume_ml   = _float(request.form.get('pack_volume_ml'))
        item.utilization_pct  = _float(request.form.get('utilization_pct'))
        if item.pack_volume_ml and item.utilization_pct:
            item.usable_volume_ml = item.pack_volume_ml * item.utilization_pct
        item.min_qty_per_year = _int(request.form.get('min_qty_per_year'))
        # Kit model fields
        item.tests_per_kit       = _int(request.form.get('tests_per_kit'))
        # Coag-specific fields
        item.sai_mat_number      = request.form.get('sai_mat_number', '').strip() or item.sai_mat_number
        item.product_description = request.form.get('product_description', '').strip() or item.product_description
        item.instrument_family   = request.form.get('instrument_family', '').strip() or item.instrument_family
        item.scaling_rule        = request.form.get('scaling_rule', '').strip() or None
        item.vol_per_pack_units  = _float(request.form.get('vol_per_pack_units')) or item.vol_per_pack_units
        item.assay_key           = request.form.get('assay_key', '').strip() or None
        item.notes               = request.form.get('notes', '').strip() or None
        item.is_primary          = request.form.get('is_primary') == '1'
        db.session.commit()
        flash('Consumable updated.', 'success')
        return redirect(url_for('admin.consumables', category=item.instrument_category))
    fields = [
        {'name': 'product_name',       'label': 'Product Name',        'type': 'text',   'required': True, 'value': item.product_name},
        {'name': 'sku',                'label': 'SAI SKU',             'type': 'text',   'value': item.sku or ''},
        {'name': 'mat_number',         'label': 'Material #',          'type': 'text',   'value': item.mat_number or ''},
        {'name': 'sai_mat_number',     'label': 'SAI Mat #',           'type': 'text',   'value': item.sai_mat_number or ''},
        {'name': 'product_description','label': 'Product Description', 'type': 'text',   'value': item.product_description or ''},
        {'name': 'instrument_family',  'label': 'Instrument Family',   'type': 'text',   'value': item.instrument_family or '', 'hint': 'e.g. CA-600, coag, CN-3000'},
        {'name': 'consumable_type',    'label': 'Consumable Type',     'type': 'text',   'value': item.consumable_type, 'hint': 'reagent_liquid / qc_material / reagent_kit / qc_control / calibrator / cleaning / cuvette / accessory'},
        {'name': 'scaling_rule',       'label': 'Scaling Rule',        'type': 'text',   'value': item.scaling_rule or '', 'hint': 'cal_runs / fixed / daily / tests / weekly'},
        {'name': 'vol_per_pack_units', 'label': 'Vol / Pack (units)',  'type': 'number', 'value': item.vol_per_pack_units or ''},
        {'name': 'assay_key',          'label': 'Assay Key',           'type': 'text',   'value': item.assay_key or ''},
        {'name': 'notes',              'label': 'Notes',               'type': 'text',   'value': item.notes or ''},
        {'name': 'is_primary',         'label': 'Is Primary (1=yes)',  'type': 'number', 'value': 1 if item.is_primary else 0},
        {'name': 'pack_volume_ml',     'label': 'Pack Volume (mL)',    'type': 'number', 'value': item.pack_volume_ml or '', 'hint': 'Hematology only'},
        {'name': 'utilization_pct',    'label': 'Utilization (0-1)',   'type': 'number', 'step': '0.01', 'value': item.utilization_pct or ''},
        {'name': 'min_qty_per_year',   'label': 'Min Qty / Year',      'type': 'number', 'value': item.min_qty_per_year or 0, 'hint': 'Hematology only'},
        {'name': 'tests_per_kit',      'label': 'Tests / Kit',         'type': 'number', 'value': item.tests_per_kit or '', 'hint': 'Coagulation reagent kits only'},
    ]
    return render_template('admin/form.html',
        title=f'Edit Consumable — {item.product_name}',
        item=item, fields=fields,
        back_url=url_for('admin.consumables', category=item.instrument_category))


@admin_bp.route('/consumables/new', methods=['GET', 'POST'])
@login_required
def add_consumable():
    category = request.args.get('category', 'coagulation')
    if request.method == 'POST':
        item = Consumable(
            instrument_category = request.form.get('instrument_category', category).strip(),
            instrument_family   = request.form.get('instrument_family', '').strip() or None,
            consumable_type     = request.form.get('consumable_type', '').strip(),
            product_name        = request.form.get('product_name', '').strip(),
            sku                 = request.form.get('sku', '').strip() or None,
            mat_number          = request.form.get('mat_number', '').strip() or None,
            sai_mat_number      = request.form.get('sai_mat_number', '').strip() or None,
            product_description = request.form.get('product_description', '').strip() or None,
            scaling_rule        = request.form.get('scaling_rule', '').strip() or None,
            vol_per_pack_units  = _float(request.form.get('vol_per_pack_units')),
            assay_key           = request.form.get('assay_key', '').strip() or None,
            role                = request.form.get('role', '').strip() or None,
            notes               = request.form.get('notes', '').strip() or None,
            is_primary          = request.form.get('is_primary') == '1',
            # hema fields
            pack_volume_ml      = _float(request.form.get('pack_volume_ml')),
            utilization_pct     = _float(request.form.get('utilization_pct')),
            min_qty_per_year    = _int(request.form.get('min_qty_per_year')),
            tests_per_kit       = _int(request.form.get('tests_per_kit')),
        )
        db.session.add(item)
        db.session.commit()
        flash(f"Consumable '{item.product_name}' added.", 'success')
        return redirect(url_for('admin.consumables',
                                category=item.instrument_category))
    # GET — show blank form
    return render_template('admin/consumable_new.html', category=category)


@admin_bp.route('/consumables/<int:id>/delete', methods=['POST'])
@login_required
def delete_consumable(id):
    item = Consumable.query.get_or_404(id)
    cat  = item.instrument_category
    name = item.product_name
    db.session.delete(item)
    db.session.commit()
    flash(f"Deleted consumable '{name}'.", 'success')
    return redirect(url_for('admin.consumables', category=cat))





    family = request.args.get('family', 'XN')
    items  = (InstrumentPack.query.filter_by(instrument_family=family)
              .order_by(InstrumentPack.sort_order).all())
    families = [r[0] for r in db.session.query(InstrumentPack.instrument_family).distinct()]
    return render_template('admin/instrument_packs.html',
        title='Instrument Packs', items=items, families=families, selected_family=family)


@admin_bp.route('/instrument-packs/add', methods=['GET', 'POST'])
@login_required
def add_instrument_pack():
    if request.method == 'POST':
        item = InstrumentPack(
            instrument_family = request.form['instrument_family'].strip(),
            product_name      = request.form['product_name'].strip(),
            pack_volume_ml    = _float(request.form.get('pack_volume_ml')) or None,
            utilization_pct   = _float(request.form.get('utilization_pct')) or None,
            usable_volume_ml  = _float(request.form.get('usable_volume_ml')) or None,
            min_qty_per_year  = _int(request.form.get('min_qty_per_year')),
            reagent_type      = request.form.get('reagent_type', ''),
            is_primary        = request.form.get('is_primary') == 'on',
            notes             = request.form.get('notes', ''),
        )
        db.session.add(item)
        db.session.commit()
        flash('Pack added.', 'success')
        return redirect(url_for('admin.instrument_packs', family=item.instrument_family))
    return render_template('admin/form.html', title='Add Instrument Pack', item=None,
        fields=_pack_fields(), back_url=url_for('admin.instrument_packs'))


@admin_bp.route('/instrument-packs/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_instrument_pack(id):
    item = InstrumentPack.query.get_or_404(id)
    if request.method == 'POST':
        item.instrument_family = request.form['instrument_family'].strip()
        item.product_name      = request.form['product_name'].strip()
        item.pack_volume_ml    = _float(request.form.get('pack_volume_ml')) or None
        item.utilization_pct   = _float(request.form.get('utilization_pct')) or None
        item.usable_volume_ml  = _float(request.form.get('usable_volume_ml')) or None
        item.min_qty_per_year  = _int(request.form.get('min_qty_per_year'))
        item.reagent_type      = request.form.get('reagent_type', '')
        item.is_primary        = request.form.get('is_primary') == 'on'
        item.notes             = request.form.get('notes', '')
        db.session.commit()
        flash('Pack updated.', 'success')
        return redirect(url_for('admin.instrument_packs', family=item.instrument_family))
    return render_template('admin/form.html', title='Edit Instrument Pack', item=item,
        fields=_pack_fields(item),
        back_url=url_for('admin.instrument_packs', family=item.instrument_family))


@admin_bp.route('/instrument-packs/<int:id>/delete', methods=['POST'])
@login_required
def delete_instrument_pack(id):
    item = InstrumentPack.query.get_or_404(id)
    family = item.instrument_family
    db.session.delete(item)
    db.session.commit()
    flash('Pack deleted.', 'success')
    return redirect(url_for('admin.instrument_packs', family=family))


def _pack_fields(item=None):
    return [
        {'name': 'instrument_family', 'label': 'Instrument Family', 'type': 'text',     'required': True, 'value': getattr(item, 'instrument_family', 'XN'), 'hint': 'Must match sheet name: XN, XN-30, UC, …'},
        {'name': 'product_name',      'label': 'Product Name',       'type': 'text',     'required': True, 'value': getattr(item, 'product_name', '')},
        {'name': 'pack_volume_ml',    'label': 'Pack Volume (mL)',    'type': 'number',   'step': '0.01',   'value': getattr(item, 'pack_volume_ml', ''), 'hint': 'Total container volume'},
        {'name': 'utilization_pct',   'label': 'Utilization (0–1)',   'type': 'number',   'step': '0.01',   'value': getattr(item, 'utilization_pct', 0.95), 'hint': '0.95 = 95% usable'},
        {'name': 'usable_volume_ml',  'label': 'Usable Volume (mL)', 'type': 'number',   'step': '0.01',   'value': getattr(item, 'usable_volume_ml', ''), 'hint': 'pack_vol × utilization'},
        {'name': 'min_qty_per_year',  'label': 'Min Qty / Year',     'type': 'number',   'value': getattr(item, 'min_qty_per_year', 0)},
        {'name': 'reagent_type',      'label': 'Reagent Type',       'type': 'text',     'value': getattr(item, 'reagent_type', ''), 'hint': 'CBC, WNR, WDF, WPC, PLT-F, RET, SP, QC, Consumable'},
        {'name': 'is_primary',        'label': 'Primary Pack Size',  'type': 'checkbox', 'value': getattr(item, 'is_primary', False), 'hint': 'Use this pack size in default calculations'},
        {'name': 'notes',             'label': 'Notes',              'type': 'textarea', 'value': getattr(item, 'notes', '')},
    ]


# ── System Configs ─────────────────────────────────────────────────────────────

@admin_bp.route('/system-configs')
@login_required
def system_configs():
    family = request.args.get('family', 'XN')
    items  = (SystemConfig.query.filter_by(instrument_family=family)
              .order_by(SystemConfig.model_code).all())
    families = [r[0] for r in db.session.query(SystemConfig.instrument_family).distinct()]
    return render_template('admin/system_configs.html',
        title='System Configs', items=items, families=families, selected_family=family)


@admin_bp.route('/system-configs/add', methods=['GET', 'POST'])
@login_required
def add_system_config():
    if request.method == 'POST':
        xn10 = _int(request.form.get('xn10_modules'))
        xn20 = _int(request.form.get('xn20_count'))
        item = SystemConfig(
            model_code        = request.form['model_code'].strip(),
            instrument_family = request.form['instrument_family'].strip(),
            xn10_modules      = xn10,
            xn20_count        = xn20,
            sp_count          = _int(request.form.get('sp_count')),
            total_analyzers   = xn10 + xn20,
            qc_sets_3         = _int(request.form.get('qc_sets_3')),
            qc_sets_6         = _int(request.form.get('qc_sets_6')),
            qc_sets_9         = _int(request.form.get('qc_sets_9')),
            notes             = request.form.get('notes', ''),
        )
        db.session.add(item)
        db.session.commit()
        flash('System config added.', 'success')
        return redirect(url_for('admin.system_configs', family=item.instrument_family))
    return render_template('admin/form.html', title='Add System Config', item=None,
        fields=_sysconfig_fields(), back_url=url_for('admin.system_configs'))


@admin_bp.route('/system-configs/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_system_config(id):
    item = SystemConfig.query.get_or_404(id)
    if request.method == 'POST':
        xn10 = _int(request.form.get('xn10_modules'))
        xn20 = _int(request.form.get('xn20_count'))
        item.model_code        = request.form['model_code'].strip()
        item.instrument_family = request.form['instrument_family'].strip()
        item.xn10_modules      = xn10
        item.xn20_count        = xn20
        item.sp_count          = _int(request.form.get('sp_count'))
        item.total_analyzers   = xn10 + xn20
        item.qc_sets_3         = _int(request.form.get('qc_sets_3'))
        item.qc_sets_6         = _int(request.form.get('qc_sets_6'))
        item.qc_sets_9         = _int(request.form.get('qc_sets_9'))
        item.notes             = request.form.get('notes', '')
        db.session.commit()
        flash('System config updated.', 'success')
        return redirect(url_for('admin.system_configs', family=item.instrument_family))
    return render_template('admin/form.html', title='Edit System Config', item=item,
        fields=_sysconfig_fields(item),
        back_url=url_for('admin.system_configs', family=item.instrument_family))


@admin_bp.route('/system-configs/<int:id>/delete', methods=['POST'])
@login_required
def delete_system_config(id):
    item = SystemConfig.query.get_or_404(id)
    family = item.instrument_family
    db.session.delete(item)
    db.session.commit()
    flash('System config deleted.', 'success')
    return redirect(url_for('admin.system_configs', family=family))


def _sysconfig_fields(item=None):
    return [
        {'name': 'model_code',        'label': 'Model Code',          'type': 'text',   'required': True, 'value': getattr(item, 'model_code', '')},
        {'name': 'instrument_family', 'label': 'Instrument Family',   'type': 'text',   'required': True, 'value': getattr(item, 'instrument_family', 'XN')},
        {'name': 'xn10_modules',      'label': '# XN-10 Modules',    'type': 'number', 'value': getattr(item, 'xn10_modules', 0)},
        {'name': 'xn20_count',        'label': '# XN-20 Units',      'type': 'number', 'value': getattr(item, 'xn20_count', 0)},
        {'name': 'sp_count',          'label': '# SP Units',         'type': 'number', 'value': getattr(item, 'sp_count', 0)},
        {'name': 'qc_sets_3',         'label': 'QC Sets/Yr (1×3)',   'type': 'number', 'value': getattr(item, 'qc_sets_3', 0)},
        {'name': 'qc_sets_6',         'label': 'QC Sets/Yr (2×3)',   'type': 'number', 'value': getattr(item, 'qc_sets_6', 0)},
        {'name': 'qc_sets_9',         'label': 'QC Sets/Yr (3×3)',   'type': 'number', 'value': getattr(item, 'qc_sets_9', 0)},
        {'name': 'notes',             'label': 'Notes',              'type': 'textarea','value': getattr(item, 'notes', '')},
    ]


# ── XN Consumption Rates ──────────────────────────────────────────────────────

@admin_bp.route('/consumption-rates')
@login_required
def consumption_rates():
    family = request.args.get('family', 'XN')
    items = (ConsumptionRate.query
             .filter_by(instrument_family=family)
             .order_by(ConsumptionRate.event_type, ConsumptionRate.reagent_name)
             .all())
    families = [r[0] for r in db.session.query(ConsumptionRate.instrument_family).distinct()]
    return render_template('admin/consumption_rates.html',
        title='Consumption Rates', items=items, families=families, selected_family=family)


@admin_bp.route('/consumption-rates/add', methods=['GET', 'POST'])
@login_required
def add_consumption_rate():
    if request.method == 'POST':
        item = ConsumptionRate(
            instrument_family = request.form['instrument_family'].strip(),
            event_type        = request.form['event_type'].strip(),
            event_label       = request.form.get('event_label', '').strip(),
            reagent_name      = request.form['reagent_name'].strip(),
            volume_ml         = _float(request.form['volume_ml']),
            notes             = request.form.get('notes', ''),
        )
        db.session.add(item)
        db.session.commit()
        flash('Consumption rate added.', 'success')
        return redirect(url_for('admin.consumption_rates', family=item.instrument_family))
    return render_template('admin/form.html', title='Add Consumption Rate', item=None,
        fields=_consumption_rate_fields(), back_url=url_for('admin.consumption_rates'))


@admin_bp.route('/consumption-rates/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_consumption_rate(id):
    item = ConsumptionRate.query.get_or_404(id)
    if request.method == 'POST':
        item.instrument_family = request.form['instrument_family'].strip()
        item.event_type        = request.form['event_type'].strip()
        item.event_label       = request.form.get('event_label', '').strip()
        item.reagent_name      = request.form['reagent_name'].strip()
        item.volume_ml         = _float(request.form['volume_ml'])
        item.notes             = request.form.get('notes', '')
        db.session.commit()
        flash('Consumption rate updated.', 'success')
        return redirect(url_for('admin.consumption_rates', family=item.instrument_family))
    return render_template('admin/form.html', title='Edit Consumption Rate', item=item,
        fields=_consumption_rate_fields(item),
        back_url=url_for('admin.consumption_rates', family=item.instrument_family))


@admin_bp.route('/consumption-rates/<int:id>/delete', methods=['POST'])
@login_required
def delete_consumption_rate(id):
    item = ConsumptionRate.query.get_or_404(id)
    family = item.instrument_family
    db.session.delete(item)
    db.session.commit()
    flash('Consumption rate deleted.', 'success')
    return redirect(url_for('admin.consumption_rates', family=family))


def _consumption_rate_fields(item=None):
    return [
        {'name': 'instrument_family', 'label': 'Instrument Family', 'type': 'text',     'required': True,  'value': getattr(item, 'instrument_family', 'XN'),
         'hint': 'e.g. XN, XN-30, UC — must match the engine family key'},
        {'name': 'event_type',        'label': 'Event Type (engine key)', 'type': 'text', 'required': True, 'value': getattr(item, 'event_type', ''),
         'hint': 'e.g. cbc_diff, startup, shutdown, qc_sample — used by the calculation engine'},
        {'name': 'event_label',       'label': 'Event Label (display)',   'type': 'text', 'required': False, 'value': getattr(item, 'event_label', ''),
         'hint': 'Human-readable label shown in explanations'},
        {'name': 'reagent_name',      'label': 'Reagent Name',            'type': 'text', 'required': True,  'value': getattr(item, 'reagent_name', ''),
         'hint': 'Must exactly match the product name in the reagent pack table'},
        {'name': 'volume_ml',         'label': 'Volume per Event (mL)',   'type': 'number','step': '0.0001', 'required': True, 'value': getattr(item, 'volume_ml', ''),
         'hint': 'mL consumed per test / cycle / sample.  Use 0 if not consumed in this event.'},
        {'name': 'notes',             'label': 'Notes',                   'type': 'textarea', 'value': getattr(item, 'notes', '')},
    ]


# ── DC-1 Lookup ───────────────────────────────────────────────────────────────

@admin_bp.route('/dc1-lookup')
@login_required
def dc1_lookup():
    items = DC1LookupRow.query.order_by(DC1LookupRow.volume_from).all()
    return render_template('admin/table.html',
        title='DC-1 PPA Lookup Table', items=items,
        columns=['volume_from', 'volume_to', 'smart_card_300', 'smart_card_900'],
        edit_route='admin.edit_dc1_lookup',
        delete_route='admin.delete_dc1_lookup',
        add_route='admin.add_dc1_lookup')


@admin_bp.route('/dc1-lookup/add', methods=['GET', 'POST'])
@login_required
def add_dc1_lookup():
    if request.method == 'POST':
        item = DC1LookupRow(
            volume_from=_int(request.form['volume_from']),
            volume_to=_int(request.form['volume_to']),
            smart_card_300=_int(request.form.get('smart_card_300', 0)),
            smart_card_900=_int(request.form.get('smart_card_900', 0)),
        )
        db.session.add(item)
        db.session.commit()
        flash('DC-1 lookup row added.', 'success')
        return redirect(url_for('admin.dc1_lookup'))
    return render_template('admin/form.html', title='Add DC-1 Lookup Row', item=None,
        fields=_dc1_lookup_fields())


@admin_bp.route('/dc1-lookup/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_dc1_lookup(id):
    item = DC1LookupRow.query.get_or_404(id)
    if request.method == 'POST':
        item.volume_from = _int(request.form['volume_from'])
        item.volume_to = _int(request.form['volume_to'])
        item.smart_card_300 = _int(request.form.get('smart_card_300', 0))
        item.smart_card_900 = _int(request.form.get('smart_card_900', 0))
        db.session.commit()
        flash('DC-1 lookup row updated.', 'success')
        return redirect(url_for('admin.dc1_lookup'))
    return render_template('admin/form.html', title='Edit DC-1 Lookup Row', item=item,
        fields=_dc1_lookup_fields(item))


@admin_bp.route('/dc1-lookup/<int:id>/delete', methods=['POST'])
@login_required
def delete_dc1_lookup(id):
    item = DC1LookupRow.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash('DC-1 lookup row deleted.', 'success')
    return redirect(url_for('admin.dc1_lookup'))


def _dc1_lookup_fields(item=None):
    return [
        {'name': 'volume_from',    'label': 'Volume From (reviews/yr)', 'type': 'number', 'required': True, 'value': getattr(item, 'volume_from', '')},
        {'name': 'volume_to',      'label': 'Volume To (reviews/yr)',   'type': 'number', 'required': True, 'value': getattr(item, 'volume_to', '')},
        {'name': 'smart_card_300', 'label': 'Smart Card 300 Qty',       'type': 'number', 'value': getattr(item, 'smart_card_300', 0)},
        {'name': 'smart_card_900', 'label': 'Smart Card 900 Qty',       'type': 'number', 'value': getattr(item, 'smart_card_900', 0)},
    ]


# ── SENTiFIT Products ─────────────────────────────────────────────────────────

@admin_bp.route('/sentifit-products')
@login_required
def sentifit_products():
    items = SENTiFITProduct.query.order_by(SENTiFITProduct.analyzer_model, SENTiFITProduct.sort_order).all()
    return render_template('admin/table.html',
        title='SENTiFIT Products', items=items,
        columns=['analyzer_model', 'item_name', 'ref_code', 'product_type', 'tests_per_kit'],
        edit_route='admin.edit_sentifit',
        delete_route='admin.delete_sentifit',
        add_route='admin.add_sentifit')


@admin_bp.route('/sentifit-products/add', methods=['GET', 'POST'])
@login_required
def add_sentifit():
    if request.method == 'POST':
        item = SENTiFITProduct(
            analyzer_model=request.form.get('analyzer_model', '800'),
            item_name=request.form['item_name'],
            ref_code=request.form.get('ref_code', ''),
            package_description=request.form.get('package_description', ''),
            product_type=request.form.get('product_type', ''),
            tests_per_kit=_float(request.form.get('tests_per_kit')),
            sort_order=_int(request.form.get('sort_order')),
            notes=request.form.get('notes', ''),
        )
        db.session.add(item)
        db.session.commit()
        flash('SENTiFIT product added.', 'success')
        return redirect(url_for('admin.sentifit_products'))
    return render_template('admin/form.html', title='Add SENTiFIT Product', item=None,
        fields=_sentifit_fields())


@admin_bp.route('/sentifit-products/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_sentifit(id):
    item = SENTiFITProduct.query.get_or_404(id)
    if request.method == 'POST':
        item.analyzer_model = request.form.get('analyzer_model', '800')
        item.item_name = request.form['item_name']
        item.ref_code = request.form.get('ref_code', '')
        item.package_description = request.form.get('package_description', '')
        item.product_type = request.form.get('product_type', '')
        item.tests_per_kit = _float(request.form.get('tests_per_kit'))
        item.sort_order = _int(request.form.get('sort_order'))
        item.notes = request.form.get('notes', '')
        db.session.commit()
        flash('SENTiFIT product updated.', 'success')
        return redirect(url_for('admin.sentifit_products'))
    return render_template('admin/form.html', title='Edit SENTiFIT Product', item=item,
        fields=_sentifit_fields(item))


@admin_bp.route('/sentifit-products/<int:id>/delete', methods=['POST'])
@login_required
def delete_sentifit(id):
    item = SENTiFITProduct.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash('SENTiFIT product deleted.', 'success')
    return redirect(url_for('admin.sentifit_products'))


def _sentifit_fields(item=None):
    return [
        {'name': 'analyzer_model',       'label': 'Analyzer Model',       'type': 'select',  'options': ['800', '270'], 'value': getattr(item, 'analyzer_model', '800')},
        {'name': 'item_name',            'label': 'Item Name',            'type': 'text',    'required': True, 'value': getattr(item, 'item_name', '')},
        {'name': 'ref_code',             'label': 'Ref Code',             'type': 'text',    'value': getattr(item, 'ref_code', '')},
        {'name': 'package_description',  'label': 'Package Description',  'type': 'text',    'value': getattr(item, 'package_description', '')},
        {'name': 'product_type',         'label': 'Product Type',         'type': 'text',    'value': getattr(item, 'product_type', '')},
        {'name': 'tests_per_kit',        'label': 'Tests per Kit',        'type': 'number',  'step': '0.001', 'value': getattr(item, 'tests_per_kit', '')},
        {'name': 'sort_order',           'label': 'Sort Order',           'type': 'number',  'value': getattr(item, 'sort_order', 0)},
        {'name': 'notes',                'label': 'Notes',                'type': 'textarea','value': getattr(item, 'notes', '')},
    ]


# ── GloCyte Reagents ──────────────────────────────────────────────────────────

@admin_bp.route('/glocyte-reagents')
@login_required
def glocyte_reagents():
    items = GloCyteReagent.query.order_by(GloCyteReagent.sort_order).all()
    return render_template('admin/table.html',
        title='GloCyte Reagents', items=items,
        columns=['product_name', 'product_type', 'tests_per_pack', 'min_qty_per_year',
                 'csf_analysis_qty', 'qc_test_qty', 'background_check_qty'],
        edit_route='admin.edit_glocyte',
        delete_route='admin.delete_glocyte',
        add_route='admin.add_glocyte')


@admin_bp.route('/glocyte-reagents/add', methods=['GET', 'POST'])
@login_required
def add_glocyte():
    if request.method == 'POST':
        item = GloCyteReagent(
            part_number=request.form.get('part_number', ''),
            product_name=request.form['product_name'],
            product_type=request.form.get('product_type', ''),
            pack_size=_int(request.form.get('pack_size')),
            tests_per_pack=_int(request.form.get('tests_per_pack')),
            min_qty_per_year=_int(request.form.get('min_qty_per_year')),
            csf_analysis_qty=_float(request.form.get('csf_analysis_qty', 0)),
            qc_test_qty=_float(request.form.get('qc_test_qty', 0)),
            background_check_qty=_float(request.form.get('background_check_qty', 0)),
            sort_order=_int(request.form.get('sort_order')),
        )
        db.session.add(item)
        db.session.commit()
        flash('GloCyte reagent added.', 'success')
        return redirect(url_for('admin.glocyte_reagents'))
    return render_template('admin/form.html', title='Add GloCyte Reagent', item=None,
        fields=_glocyte_fields())


@admin_bp.route('/glocyte-reagents/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_glocyte(id):
    item = GloCyteReagent.query.get_or_404(id)
    if request.method == 'POST':
        item.part_number = request.form.get('part_number', '')
        item.product_name = request.form['product_name']
        item.product_type = request.form.get('product_type', '')
        item.pack_size = _int(request.form.get('pack_size'))
        item.tests_per_pack = _int(request.form.get('tests_per_pack'))
        item.min_qty_per_year = _int(request.form.get('min_qty_per_year'))
        item.csf_analysis_qty = _float(request.form.get('csf_analysis_qty', 0))
        item.qc_test_qty = _float(request.form.get('qc_test_qty', 0))
        item.background_check_qty = _float(request.form.get('background_check_qty', 0))
        item.sort_order = _int(request.form.get('sort_order'))
        db.session.commit()
        flash('GloCyte reagent updated.', 'success')
        return redirect(url_for('admin.glocyte_reagents'))
    return render_template('admin/form.html', title='Edit GloCyte Reagent', item=item,
        fields=_glocyte_fields(item))


@admin_bp.route('/glocyte-reagents/<int:id>/delete', methods=['POST'])
@login_required
def delete_glocyte(id):
    item = GloCyteReagent.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash('GloCyte reagent deleted.', 'success')
    return redirect(url_for('admin.glocyte_reagents'))


def _glocyte_fields(item=None):
    return [
        {'name': 'part_number',           'label': 'Part Number',          'type': 'text',   'value': getattr(item, 'part_number', '')},
        {'name': 'product_name',          'label': 'Product Name',         'type': 'text',   'required': True, 'value': getattr(item, 'product_name', '')},
        {'name': 'product_type',          'label': 'Product Type',         'type': 'text',   'value': getattr(item, 'product_type', '')},
        {'name': 'pack_size',             'label': 'Pack Size (units)',     'type': 'number', 'value': getattr(item, 'pack_size', '')},
        {'name': 'tests_per_pack',        'label': 'Tests per Pack',       'type': 'number', 'value': getattr(item, 'tests_per_pack', '')},
        {'name': 'min_qty_per_year',      'label': 'Min Qty/Year',         'type': 'number', 'value': getattr(item, 'min_qty_per_year', 0)},
        {'name': 'csf_analysis_qty',      'label': 'Used per CSF Analysis','type': 'number', 'step': '0.001', 'value': getattr(item, 'csf_analysis_qty', 0)},
        {'name': 'qc_test_qty',           'label': 'Used per QC Test',     'type': 'number', 'step': '0.001', 'value': getattr(item, 'qc_test_qty', 0)},
        {'name': 'background_check_qty',  'label': 'Used per BG Check',    'type': 'number', 'step': '0.001', 'value': getattr(item, 'background_check_qty', 0)},
        {'name': 'sort_order',            'label': 'Sort Order',           'type': 'number', 'value': getattr(item, 'sort_order', 0)},
    ]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _float(val):
    try:
        return float(val) if val not in (None, '') else None
    except (ValueError, TypeError):
        return None


def _int(val):
    try:
        return int(float(val)) if val not in (None, '') else None
    except (ValueError, TypeError):
        return None


# ─── COAG ANALYSERS ───────────────────────────────────────────────────────────

@admin_bp.route('/coag-analysers')
@login_required
def coag_analysers():
    items = Instrument.query.filter_by(instrument_category='coagulation').order_by(Instrument.sort_order).all()
    return render_template('admin/coag_analysers.html', items=items)


@admin_bp.route('/coag-analysers/add', methods=['GET', 'POST'])
@login_required
def add_coag_analyser():
    if request.method == 'POST':
        item = Instrument(instrument_category='coagulation', 
            code           = request.form['code'].strip(),
            name           = request.form['name'].strip(),
            active         = request.form.get('active') == 'on',
            clean1_base    = _int(request.form.get('clean1_base')) or 24,
            clean2_base    = _int(request.form.get('clean2_base')) or 26,
            uses_5l_clean2 = request.form.get('uses_5l_clean2') == 'on',
            uses_cuvettes  = request.form.get('uses_cuvettes') == 'on',
            sort_order     = _int(request.form.get('sort_order')) or 0,
        )
        db.session.add(item)
        db.session.commit()
        flash('Coag analyser added.', 'success')
        return redirect(url_for('admin.coag_analysers'))
    return render_template('admin/form.html', title='Add Coag Analyser', item=None,
        fields=_coag_analyser_fields(),
        back_url=url_for('admin.coag_analysers'))


@admin_bp.route('/coag-analysers/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_coag_analyser(id):
    item = Instrument.query.get_or_404(id)
    if request.method == 'POST':
        item.code           = request.form['code'].strip()
        item.name           = request.form['name'].strip()
        item.active         = request.form.get('active') == 'on'
        item.clean1_base    = _int(request.form.get('clean1_base')) or 24
        item.clean2_base    = _int(request.form.get('clean2_base')) or 26
        item.uses_5l_clean2 = request.form.get('uses_5l_clean2') == 'on'
        item.uses_cuvettes  = request.form.get('uses_cuvettes') == 'on'
        item.sort_order     = _int(request.form.get('sort_order')) or 0
        db.session.commit()
        flash('Coag analyser updated.', 'success')
        return redirect(url_for('admin.coag_analysers'))
    return render_template('admin/form.html', title='Edit Coag Analyser', item=item,
        fields=_coag_analyser_fields(item),
        back_url=url_for('admin.coag_analysers'))


@admin_bp.route('/coag-analysers/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_analyser(id):
    item = Instrument.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash('Coag analyser deleted.', 'success')
    return redirect(url_for('admin.coag_analysers'))


def _coag_analyser_fields(item=None):
    return [
        {'name': 'code',           'label': 'Analyser Code',          'type': 'text',     'required': True, 'value': getattr(item, 'code', ''),           'hint': 'e.g. CN-3000'},
        {'name': 'name',           'label': 'Display Name',           'type': 'text',     'required': True, 'value': getattr(item, 'name', '')},
        {'name': 'clean1_base',    'label': 'Clean I packs/yr (base)','type': 'number',   'value': getattr(item, 'clean1_base', 24),   'hint': 'Annual Clean I 50mL packs for one analyser running a full menu'},
        {'name': 'clean2_base',    'label': 'Clean II packs/yr (base)','type': 'number',  'value': getattr(item, 'clean2_base', 26),   'hint': 'Annual Clean II packs (500mL or 5L depending on flag below)'},
        {'name': 'uses_5l_clean2', 'label': 'Uses 5L Clean II?',      'type': 'checkbox', 'value': getattr(item, 'uses_5l_clean2', False), 'hint': 'CS-5100 uses 5L format; all others use 500mL'},
        {'name': 'uses_cuvettes',  'label': 'Uses Cuvettes?',         'type': 'checkbox', 'value': getattr(item, 'uses_cuvettes', True),  'hint': 'CN-series use cuvettes; CS-series do not'},
        {'name': 'active',         'label': 'Active',                 'type': 'checkbox', 'value': getattr(item, 'active', True)},
        {'name': 'sort_order',     'label': 'Sort Order',             'type': 'number',   'value': getattr(item, 'sort_order', 0)},
    ]


# ─── COAG ASSAYS ──────────────────────────────────────────────────────────────

@admin_bp.route('/coag-assays')
@login_required
def coag_assays():
    items = CoagAssay.query.order_by(CoagAssay.sort_order).all()
    return render_template('admin/coag_assays.html', items=items)


@admin_bp.route('/coag-assays/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_coag_assay(id):
    item = CoagAssay.query.get_or_404(id)
    if request.method == 'POST':
        item.display_name         = request.form['display_name'].strip()
        item.reagent_sku          = request.form.get('reagent_sku', '').strip()
        item.reagent_name         = request.form.get('reagent_name', '').strip()
        item.mat_number           = request.form.get('mat_number', '').strip()
        item.tests_per_kit        = _int(request.form.get('tests_per_kit')) or 0
        item.tests_per_kit_medium = _int(request.form.get('tests_per_kit_medium'))
        item.tests_per_kit_large  = _int(request.form.get('tests_per_kit_large'))
        item.include_factor       = _int(request.form.get('include_factor')) or 0
        item.clean_fraction       = _float(request.form.get('clean_fraction')) or 0.0
        db.session.commit()
        flash('Coag assay updated.', 'success')
        return redirect(url_for('admin.coag_assays'))
    return render_template('admin/form.html', title=f'Edit Coag Assay — {item.display_name}',
        item=item, fields=_coag_assay_fields(item),
        back_url=url_for('admin.coag_assays'))


def _coag_assay_fields(item=None):
    return [
        {'name': 'display_name',        'label': 'Display Name',          'type': 'text',   'required': True, 'value': getattr(item, 'display_name', '')},
        {'name': 'reagent_sku',         'label': 'Primary SKU',           'type': 'text',   'value': getattr(item, 'reagent_sku', ''),    'hint': 'SAI_ SKU for default/Small size'},
        {'name': 'reagent_name',        'label': 'Product Name',          'type': 'text',   'value': getattr(item, 'reagent_name', '')},
        {'name': 'mat_number',          'label': 'SAI Material #',        'type': 'text',   'value': getattr(item, 'mat_number', '')},
        {'name': 'tests_per_kit',       'label': 'Tests / Kit (Small)',   'type': 'number', 'value': getattr(item, 'tests_per_kit', 0),   'hint': 'From workbook row 15-24 col D'},
        {'name': 'tests_per_kit_medium','label': 'Tests / Kit (Medium)',  'type': 'number', 'value': getattr(item, 'tests_per_kit_medium', ''), 'hint': 'AT Medium only (300)'},
        {'name': 'tests_per_kit_large', 'label': 'Tests / Kit (Large)',   'type': 'number', 'value': getattr(item, 'tests_per_kit_large', ''),  'hint': 'AT Large only (550)'},
        {'name': 'include_factor',      'label': 'Include Factor',        'type': 'number', 'value': getattr(item, 'include_factor', 2),  'hint': '1 = FVL/AT, 2 = all others, 0 = combined (Anti-Xa Apixaban)'},
        {'name': 'clean_fraction',      'label': 'Clean Fraction',        'type': 'number', 'step': '0.01', 'value': getattr(item, 'clean_fraction', 0.0), 'hint': '0.03 = 3% contribution to clean-solution demand; 0.01 = 1%; 0 = none'},
    ]


# ─── COAG PRODUCTS ────────────────────────────────────────────────────────────

@admin_bp.route('/coag-products')
@login_required
def coag_products():
    from flask import redirect
    return redirect(url_for('admin.consumables', category='coagulation'))


@admin_bp.route('/coag-products/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_coag_product(id):
    item = Consumable.query.get_or_404(id)
    if request.method == 'POST':
        item.sku          = request.form.get('sku', '').strip()
        item.mat_number   = request.form.get('mat_number', '').strip()
        item.product_name = request.form.get('product_name', '').strip()
        db.session.commit()
        flash('Coag product updated.', 'success')
        return redirect(url_for('admin.consumables', category='coagulation'))
    return render_template('admin/form.html', title=f'Edit Consumable — {item.role or item.product_name}',
        item=item, fields=_coag_product_fields(item),
        back_url=url_for('admin.consumables', category='coagulation'))


def _coag_product_fields(item=None):
    return [
        {'name': 'role',         'label': 'Role (read-only)',  'type': 'text', 'value': getattr(item, 'role', ''),         'hint': 'Engine key — do not change', 'readonly': True},
        {'name': 'sku',          'label': 'SAI SKU',           'type': 'text', 'value': getattr(item, 'sku', '')},
        {'name': 'mat_number',   'label': 'SAI Material #',    'type': 'text', 'value': getattr(item, 'mat_number', '')},
        {'name': 'product_name', 'label': 'Product Name',      'type': 'text', 'value': getattr(item, 'product_name', '')},
    ]


# ─── COAG PROTOCOLS ───────────────────────────────────────────────────────────


@admin_bp.route('/coag-protocols/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def coag_protocol_edit(id):
    item = CoagProtocol.query.get_or_404(id)
    if request.method == 'POST':
        item.r1_tests_per_kit  = float(request.form['r1_tests_per_kit']) if request.form.get('r1_tests_per_kit') else None
        item.r2_tests_per_kit  = float(request.form['r2_tests_per_kit']) if request.form.get('r2_tests_per_kit') else None
        item.is_default        = 'is_default' in request.form
        db.session.commit()
        flash(f'Protocol "{item.protocol_name}" updated.', 'success')
        return redirect(url_for('admin.coag_protocols', assay=item.assay_name))
    return render_template('admin/coag_protocol_edit.html', item=item)




@admin_bp.route('/coag-reagent-consumables')
@login_required
def coag_reagent_consumables():
    analyser_filter = request.args.get('analyser', '')
    assay_filter    = request.args.get('assay', '')
    query = CoagReagentConsumable.query.order_by(
        CoagReagentConsumable.protocol_name,
        CoagReagentConsumable.analyser_code,
        CoagReagentConsumable.consumable_no)
    if analyser_filter:
        query = query.filter(CoagReagentConsumable.analyser_code == analyser_filter)
    if assay_filter:
        query = query.filter(CoagReagentConsumable.protocol_name.ilike(f'%{assay_filter}%'))
    items = query.all()
    analysers = [r[0] for r in db.session.query(CoagReagentConsumable.analyser_code)
                 .distinct().order_by(CoagReagentConsumable.analyser_code)]
    return render_template('admin/coag_reagent_consumables.html',
                           items=items, analysers=analysers,
                           analyser_filter=analyser_filter, assay_filter=assay_filter)


@admin_bp.route('/coag-reagent-consumables/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def coag_reagent_consumable_edit(id):
    item = CoagReagentConsumable.query.get_or_404(id)
    if request.method == 'POST':
        item.sku             = request.form.get('sku', item.sku).strip()
        item.vol_per_test_ul = float(request.form.get('vol_per_test_ul') or 0)
        item.vol_per_pack_ml = float(request.form.get('vol_per_pack_ml') or 0) or None
        db.session.commit()
        flash('Reagent consumable updated.', 'success')
        return redirect(url_for('admin.coag_reagent_consumables',
                                analyser=item.analyser_code))
    return render_template('admin/coag_reagent_consumable_edit.html', item=item)



@admin_bp.route('/coag-stability')
@login_required
def coag_stability():
    sku_filter = request.args.get('sku', '').strip()
    query = CoagProductStability.query.order_by(CoagProductStability.sku)
    if sku_filter:
        query = query.filter(CoagProductStability.sku.ilike(f'%{sku_filter}%'))
    items = query.all()
    return render_template('admin/coag_stability.html',
                           items=items, sku_filter=sku_filter)



@admin_bp.route('/coag-settings')  # legacy — redirects to general_settings
@login_required
def coag_settings_redirect():
    return redirect(url_for('admin.general_settings'), 301)

@admin_bp.route('/general-settings', methods=['GET', 'POST'])
@login_required
def general_settings():
    settings = AppSettings.get()
    if request.method == 'POST':
        settings.hours_per_day   = int(request.form.get('hours_per_day', 8))
        settings.default_batches = int(request.form.get('default_batches', 26))
        settings.repeat_rate_pct = float(request.form.get('repeat_rate_pct', 5.0))
        settings.xlsm_enabled    = request.form.get('xlsm_enabled') == '1'
        db.session.commit()
        flash('Settings saved.', 'success')
        return redirect(url_for('admin.general_settings'))
    return render_template('admin/general_settings.html', settings=settings)



@admin_bp.route('/coag-protocols')
@login_required
def coag_protocols():
    assay_filter = request.args.get('assay', '')
    query = CoagProtocol.query.order_by(CoagProtocol.source_row)
    if assay_filter:
        query = query.filter(CoagProtocol.assay_name == assay_filter)
    items = query.all()
    # Get distinct assay names for the filter dropdown
    assay_names = [r[0] for r in db.session.query(CoagProtocol.assay_name).distinct().order_by(CoagProtocol.assay_name)]
    return render_template('admin/coag_protocols.html',
                           items=items,
                           assay_names=assay_names,
                           selected_assay=assay_filter)


# ─── CoagAssay add / delete ──────────────────────────────────────────────────

@admin_bp.route('/coag-assays/new', methods=['GET', 'POST'])
@login_required
def add_coag_assay():
    if request.method == 'POST':
        item = CoagAssay(
            assay_key         = request.form.get('assay_key', '').strip(),
            display_name      = request.form.get('display_name', '').strip(),
            include_factor    = _int(request.form.get('include_factor')) or 2,
            ctrl_n_applies    = request.form.get('ctrl_n_applies') == '1',
            ctrl_p_applies    = request.form.get('ctrl_p_applies') == '1',
            hep_ctrl_applies  = request.form.get('hep_ctrl_applies') == '1',
            proc_ctrl_applies = request.form.get('proc_ctrl_applies') == '1',
            apix_ctrl_applies = request.form.get('apix_ctrl_applies') == '1',
            clean_fraction    = _float(request.form.get('clean_fraction')) or 0.01,
            needs_ovb         = request.form.get('needs_ovb') == '1',
            needs_shp         = request.form.get('needs_shp') == '1',
            uses_cuvettes     = request.form.get('uses_cuvettes') == '1',
            sort_order        = _int(request.form.get('sort_order')) or 0,
        )
        db.session.add(item)
        db.session.commit()
        flash(f"CoagAssay '{item.assay_key}' added.", 'success')
        return redirect(url_for('admin.coag_assays'))
    return render_template('admin/coag_assay_new.html')


@admin_bp.route('/coag-assays/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_assay(id):
    item = CoagAssay.query.get_or_404(id)
    name = item.assay_key
    db.session.delete(item)
    db.session.commit()
    flash(f"Deleted CoagAssay '{name}'.", 'success')
    return redirect(url_for('admin.coag_assays'))


# ─── CoagProtocol add / delete ───────────────────────────────────────────────

@admin_bp.route('/coag-protocols/new', methods=['GET', 'POST'])
@login_required
def add_coag_protocol():
    if request.method == 'POST':
        item = CoagProtocol(
            assay_name        = request.form.get('assay_name', '').strip(),
            protocol_name     = request.form.get('protocol_name', '').strip() or None,
            r1_sku            = request.form.get('r1_sku', '').strip() or None,
            r1_tests_per_kit  = _float(request.form.get('r1_tests_per_kit')),
            r1_vials_per_kit  = _float(request.form.get('r1_vials_per_kit')),
            r2_sku            = request.form.get('r2_sku', '').strip() or None,
            r2_tests_per_kit  = _float(request.form.get('r2_tests_per_kit')),
            bundle_mat_number = request.form.get('bundle_mat_number', '').strip() or None,
            cal_sku           = request.form.get('cal_sku', '').strip() or None,
            cal_vials_per_run = _float(request.form.get('cal_vials_per_run')),
            cal_vials_per_kit = _float(request.form.get('cal_vials_per_kit')),
            default_cal_runs_yr = _float(request.form.get('default_cal_runs_yr')),
            n_qc_levels       = _int(request.form.get('n_qc_levels')) or 1,
            is_default        = request.form.get('is_default') == '1',
        )
        db.session.add(item)
        db.session.commit()
        flash(f"CoagProtocol '{item.protocol_name}' added.", 'success')
        return redirect(url_for('admin.coag_protocols'))
    assay_names = [r[0] for r in
        db.session.query(CoagProtocol.assay_name).distinct().order_by(CoagProtocol.assay_name)]
    return render_template('admin/coag_protocol_new.html', assay_names=assay_names)


@admin_bp.route('/coag-protocols/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_protocol(id):
    item = CoagProtocol.query.get_or_404(id)
    name = item.protocol_name or item.assay_name
    db.session.delete(item)
    db.session.commit()
    flash(f"Deleted protocol '{name}'.", 'success')
    return redirect(url_for('admin.coag_protocols'))


# ─── CoagProductStability add / delete ───────────────────────────────────────

@admin_bp.route('/coag-stability/new', methods=['GET', 'POST'])
@login_required
def add_coag_stability():
    if request.method == 'POST':
        item = CoagProductStability(
            sku               = request.form.get('sku', '').strip(),
            onboard_hrs_g1    = _float(request.form.get('onboard_hrs_g1')),
            onboard_hrs_g2    = _float(request.form.get('onboard_hrs_g2')),
            onboard_hrs_g3    = _float(request.form.get('onboard_hrs_g3')),
            onboard_hrs_g4    = _float(request.form.get('onboard_hrs_g4')),
            onboard_hrs_g5    = _float(request.form.get('onboard_hrs_g5')),
            refrigerated_hrs  = _float(request.form.get('refrigerated_hrs')),
            frozen_hrs        = _float(request.form.get('frozen_hrs')),
            routine_storage   = request.form.get('routine_storage', '').strip() or None,
            batch_storage     = request.form.get('batch_storage', '').strip() or None,
            vials_per_batch   = _int(request.form.get('vials_per_batch')),
            default_batches_yr = _int(request.form.get('default_batches_yr')),
        )
        db.session.add(item)
        db.session.commit()
        flash(f"Stability row '{item.sku}' added.", 'success')
        return redirect(url_for('admin.coag_stability'))
    return render_template('admin/coag_stability_new.html')


@admin_bp.route('/coag-stability/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_stability(id):
    item = CoagProductStability.query.get_or_404(id)
    name = item.sku
    db.session.delete(item)
    db.session.commit()
    flash(f"Deleted stability row '{name}'.", 'success')
    return redirect(url_for('admin.coag_stability'))


# ─── CoagReagentConsumable add / delete ──────────────────────────────────────

@admin_bp.route('/coag-reagent-consumables/new', methods=['GET', 'POST'])
@login_required
def add_coag_reagent_consumable():
    if request.method == 'POST':
        item = CoagReagentConsumable(
            protocol_name          = request.form.get('protocol_name', '').strip(),
            analyser_code          = request.form.get('analyser_code', '').strip(),
            consumable_no          = _int(request.form.get('consumable_no')) or 1,
            sku                    = request.form.get('sku', '').strip(),
            vol_per_test_ul        = _float(request.form.get('vol_per_test_ul')) or 0.0,
            vol_per_pack_ml        = _float(request.form.get('vol_per_pack_ml')),
            annual_base_rinse_ul   = _float(request.form.get('annual_base_rinse_ul')) or 0.0,
            startup_ul_per_assay_yr = _float(request.form.get('startup_ul_per_assay_yr')) or 0.0,
        )
        db.session.add(item)
        db.session.commit()
        flash(f"Reagent consumable '{item.sku}' added.", 'success')
        return redirect(url_for('admin.coag_reagent_consumables'))
    analysers = ['CA-600', 'CN-3000', 'CN-3500', 'CN-6000', 'CN-6500',
                 'CS-5100', 'CS-2500', 'CS-2400', 'CS-1600']
    protocols = [r[0] for r in
        db.session.query(CoagProtocol.protocol_name).distinct().order_by(CoagProtocol.protocol_name)
        if r[0]]
    return render_template('admin/coag_reagent_consumable_new.html',
                           analysers=analysers, protocols=protocols)


@admin_bp.route('/coag-reagent-consumables/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_reagent_consumable(id):
    item = CoagReagentConsumable.query.get_or_404(id)
    name = f"{item.protocol_name}/{item.analyser_code}/{item.sku}"
    db.session.delete(item)
    db.session.commit()
    flash(f"Deleted '{name}'.", 'success')
    return redirect(url_for('admin.coag_reagent_consumables'))



# ─── CoagAssayAvailability admin view ────────────────────────────────────────

@admin_bp.route('/coag-availability')
@login_required
def coag_availability():
    from app.models import CoagAssayAvailability
    rows = CoagAssayAvailability.query.order_by(
        CoagAssayAvailability.instrument_series,
        CoagAssayAvailability.slot_number).all()
    # Group by series for display
    from collections import defaultdict
    by_series = defaultdict(list)
    for r in rows:
        by_series[r.instrument_series].append(r)
    return render_template('admin/coag_availability.html',
                           by_series=dict(by_series))


@admin_bp.route('/coag-availability/<int:id>/delete', methods=['POST'])
@login_required
def delete_coag_availability(id):
    from app.models import CoagAssayAvailability
    item = CoagAssayAvailability.query.get_or_404(id)
    db.session.delete(item)
    db.session.commit()
    flash('Availability row deleted.', 'success')
    return redirect(url_for('admin.coag_availability'))


@admin_bp.route('/coag-availability/new', methods=['GET', 'POST'])
@login_required
def add_coag_availability():
    from app.models import CoagAssayAvailability
    if request.method == 'POST':
        item = CoagAssayAvailability(
            instrument_series=request.form.get('instrument_series', '').strip(),
            slot_number=int(request.form.get('slot_number', 0)),
            assay_name=request.form.get('assay_name', '').strip(),
        )
        db.session.add(item)
        db.session.commit()
        flash(f"Added '{item.assay_name}' → {item.instrument_series} slot {item.slot_number}.", 'success')
        return redirect(url_for('admin.coag_availability'))
    return render_template('admin/coag_availability_new.html',
                           series_options=['CA-Series', 'CS-Series', 'CN-Series'])


# ── Coag Assay Chain ─────────────────────────────────────────────────────────

@admin_bp.route('/coag-assay-chain')
@login_required
def coag_assay_chain_index():
    """Landing page: list all assay names so user can pick one."""
    import math
    assay_names = sorted(set(
        p.assay_name for p in CoagProtocol.query.order_by(CoagProtocol.assay_name).all()
        if p.assay_name
    ))
    return render_template('admin/coag_assay_chain_index.html',
                           assay_names=assay_names)


@admin_bp.route('/coag-assay-chain/<path:assay_name>')
@login_required
def coag_assay_chain(assay_name):
    """
    Full product chain for one assay:
      Protocols → R1/R2/R3 reagents → RC extra liquids → QC → calibrators → accessories → stability
    """
    import math

    # ── Protocols ─────────────────────────────────────────────────────────────
    protocols = CoagProtocol.query.filter_by(assay_name=assay_name).order_by(
        CoagProtocol.is_default.desc(), CoagProtocol.source_row).all()

    if not protocols:
        flash(f"No protocols found for assay '{assay_name}'.", 'warning')
        return redirect(url_for('admin.coag_assay_chain_index'))

    # ── Consumable lookup helper ───────────────────────────────────────────────
    all_coag_cons = Consumable.query.filter_by(instrument_category='coagulation').all()
    sku_to_cons = {c.sku: c for c in all_coag_cons if c.sku}

    def _cons(sku):
        """Return Consumable for sku, or a minimal dict if not found."""
        if not sku:
            return None
        c = sku_to_cons.get(sku)
        if c:
            return c
        # Return a placeholder so templates don't crash
        class _Missing:
            mat_number = '—'
            product_name = '(not in DB)'
            product_description = ''
            consumable_type = '—'
        return _Missing()

    # ── Enrich each protocol ──────────────────────────────────────────────────
    proto_data = []
    for p in protocols:
        # Stability
        stab = CoagProductStability.query.filter_by(sku=p.r1_sku).first()
        stab_min = None
        if stab and stab.refrigerated_hrs:
            v = stab.vials_per_batch or 1
            stab_min = math.ceil(8760 / (stab.refrigerated_hrs * v))

        # RC rows — unique SKUs with per-analyser breakdown
        rc_rows = CoagReagentConsumable.query.filter_by(
            protocol_name=p.protocol_name).order_by(
            CoagReagentConsumable.sku, CoagReagentConsumable.analyser_code).all()

        # Group RC by SKU for compact display
        rc_by_sku = {}
        for rc in rc_rows:
            key = rc.sku or '—'
            if key not in rc_by_sku:
                rc_by_sku[key] = {
                    'sku': rc.sku,
                    'cons': _cons(rc.sku),
                    'vol_per_test_ul': rc.vol_per_test_ul,
                    'vol_per_pack_ml': rc.vol_per_pack_ml,
                    'annual_base_rinse_ul': rc.annual_base_rinse_ul,
                    'analysers': [],
                }
            rc_by_sku[key]['analysers'].append(rc.analyser_code or '—')

        proto_data.append({
            'protocol':      p,
            'r1_cons':       _cons(p.r1_sku),
            'r2_cons':       _cons(p.r2_sku),
            'r3_cons':       _cons(p.r3_sku),
            'cal_cons':      _cons(p.cal_sku),
            'stab':          stab,
            'stab_min':      stab_min,
            'rc_by_sku':     list(rc_by_sku.values()),
        })

    # ── QC controls (analyser-wide — all coag QC is shared) ───────────────────
    qc_wide = (Consumable.query
               .filter_by(instrument_category='coagulation', consumable_type='qc_control')
               .filter(Consumable.assay_key == None)
               .order_by(Consumable.qc_frequency.desc(), Consumable.sku)
               .all())
    # Also assay-specific QC
    qc_assay = (Consumable.query
                .filter_by(instrument_category='coagulation', consumable_type='qc_control',
                           assay_key=assay_name)
                .all())

    # ── Calibrators ───────────────────────────────────────────────────────────
    # 1. From protocol cal_sku
    cal_from_protocol = {p.cal_sku for p in protocols if p.cal_sku}
    # 2. Explicit rows with assay_key
    cal_rows = (Consumable.query
                .filter_by(instrument_category='coagulation', consumable_type='calibrator',
                           assay_key=assay_name)
                .all())
    # 3. Analyser-wide calibrators referenced by these protocols
    cal_analyser_wide = (Consumable.query
                         .filter_by(instrument_category='coagulation', consumable_type='calibrator')
                         .filter(Consumable.assay_key == None)
                         .filter(Consumable.sku.in_(cal_from_protocol))
                         .all()) if cal_from_protocol else []

    # ── Accessories ───────────────────────────────────────────────────────────
    acc_assay = (Consumable.query
                 .filter_by(instrument_category='coagulation', consumable_type='accessory',
                            assay_key=assay_name)
                 .order_by(Consumable.scaling_rule)
                 .all())

    # ── Fixed CPQ consumables that apply to CS/CN or CA ───────────────────────
    fixed_cpq = (Consumable.query
                 .filter_by(instrument_category='coagulation', scaling_rule='fixed')
                 .filter(Consumable.instrument_family.in_(['CA', 'CS_CN', 'CS', 'CN']))
                 .order_by(Consumable.instrument_family)
                 .all())

    # ── All assay names for the sidebar ───────────────────────────────────────
    all_assay_names = sorted(set(
        p.assay_name for p in CoagProtocol.query.all() if p.assay_name
    ))

    return render_template(
        'admin/coag_assay_chain.html',
        assay_name=assay_name,
        proto_data=proto_data,
        qc_wide=qc_wide,
        qc_assay=qc_assay,
        cal_rows=cal_rows,
        cal_analyser_wide=cal_analyser_wide,
        acc_assay=acc_assay,
        fixed_cpq=fixed_cpq,
        all_assay_names=all_assay_names,
    )


@admin_bp.route('/coag-er-diagram')
@login_required
def coag_er_diagram():
    """ER diagram of all four coag tables and their join keys."""
    return render_template('admin/coag_er_diagram.html')
