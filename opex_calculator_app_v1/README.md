# Sysmex OpEx Calculator

A Flask web application that replaces the Excel-based OpEx calculator workbook.
All reference data (pack sizes, consumption rates, lookup tables) lives in a 
SQLite database that can be managed through the built-in admin UI.

## Quick Start

```bash
pip install -r requirements.txt
python seed.py path/to/OpEx_Calculator.xlsm   # seed DB from Excel
python run.py                                  # start app at http://localhost:5000
```

## Adding a New Instrument

1. Run `seed.py` with the updated Excel file, OR use the Admin UI to add rows manually
2. Create `app/calculator/engines/new_instrument.py` following the XN engine as a template
3. Register it in `app/calculator/routes.py`
4. Add input fields to `calculator/templates/calculator/index.html`

## Admin UI

Visit `/admin` — default password: `sysmex2025`
Change via `ADMIN_PASSWORD` environment variable.

## Structure

```
app/
├── calculator/engines/
│   ├── core.py          # Annual volume formulas (Calculated Usage Fields sheet)
│   ├── xn.py            # XN hematology reagent calculator
│   └── instruments.py   # A1C, DC-1, GloCyte, SENTiFIT, SP-50 calculators
├── admin/               # CRUD admin interface
├── models.py            # SQLAlchemy DB models
└── templates/           # HTML templates
seed.py                  # Populates DB from Excel workbook
config.py                # App configuration
```
