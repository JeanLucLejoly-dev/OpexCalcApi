"""
SOQL query definitions for the Sysmex OpEx Calculator Salesforce integration.

Each constant mirrors one of the 5 Display Maps that populate the XLSM:

    Display Map                → target XLS sheet
    -------------------------- -----------------------------------
    Product config             Product configuration  (root)
    Bundle Line DM             Bundle Line
    Option Line DM             Option Line
    Option Line Attributes     Option Line Attributes
    Product Attribute Values   Product Attribute Values

The Pricing Option Line sheet is derived locally from Option Line
data (mirrors the X-Author VBA `CopyConfigQuantityToPricingQuantity`
behaviour) and does not require its own query.

All queries expect a single bind variable, ``:configId``, which is
the ``Apttus_Config2__ProductConfiguration__c.Id``.

NOTE: the WHERE clauses are inferred from the Display Map / Action
Flow structure. X-Author stores its Query criteria in Salesforce
(keyed by the workbook's instance UUID) rather than in the XLSM
itself, so the literal filter cannot be extracted from the file.
If your org turns out to use a different anchor (Quote Id, Cart Id,
etc.), adjust the WHERE clauses below - nothing else in the client
needs to change.
"""

# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------

PRODUCT_CONFIGURATION_SOQL = """
SELECT Id,
       Name
FROM   Apttus_Config2__ProductConfiguration__c
WHERE  Id = '{config_id}'
""".strip()

BUNDLE_LINE_SOQL = """
SELECT Id,
       Name,
       Apttus_Config2__LineType__c,
       Apttus_Config2__LineNumber__c,
       Apttus_Config2__ItemSequence__c,
       Apttus_Config2__AttributeValueId__c,
       Apttus_Config2__PricingStatus__c,
       Apttus_Config2__ProductId__r.APTS_OpexModelStr__c
FROM   Apttus_Config2__LineItem__c
WHERE  Apttus_Config2__ConfigurationId__c = '{config_id}'
       AND Apttus_Config2__LineType__c = 'Product/Service'
ORDER BY Apttus_Config2__LineNumber__c ASC,
         Apttus_Config2__ItemSequence__c ASC
""".strip()

OPTION_LINE_SOQL = """
SELECT Id,
       Name,
       Apttus_Config2__OptionId__r.Name,
       Apttus_Config2__LineType__c,
       Apttus_Config2__LineNumber__c,
       Apttus_Config2__ItemSequence__c,
       Apttus_Config2__Quantity__c,
       Apttus_Config2__PricingStatus__c,
       Apttus_Config2__ProductId__r.Apttus_Config2__ProductType__c
FROM   Apttus_Config2__LineItem__c
WHERE  Apttus_Config2__ConfigurationId__c = '{config_id}'
       AND Apttus_Config2__LineType__c = 'Option'
ORDER BY Apttus_Config2__LineNumber__c ASC,
         Apttus_Config2__ItemSequence__c ASC
""".strip()

OPTION_LINE_ATTRIBUTES_SOQL = """
SELECT Id,
       Apttus_Config2__LineItemId__c,
       Apttus_Config2__LineItemId__r.Apttus_Config2__OptionId__r.Name,
       Apttus_Config2__LineItemId__r.Apttus_Config2__LineNumber__c,
       Apttus_Config2__LineItemId__r.Apttus_Config2__ItemSequence__c,
       Annual_Workload__c,
       QC_Day_or_QC_Batch__c,
       Repeat_Rerun__c,
       QC_Unused_Analyzer__c,
       Batches_per_Year__c,
       Routine_or_Batch_Work__c,
       ReagentSize__c,
       HepMonitoring__c
FROM   Apttus_Config2__ProductAttributeValue__c
WHERE  Apttus_Config2__LineItemId__r.Apttus_Config2__ConfigurationId__c = '{config_id}'
       AND Apttus_Config2__LineItemId__r.Apttus_Config2__LineType__c = 'Option'
ORDER BY Apttus_Config2__LineItemId__r.Apttus_Config2__LineNumber__c ASC,
         Apttus_Config2__LineItemId__r.Apttus_Config2__ItemSequence__c ASC
""".strip()

# Product Attribute Values DM - the widest query (57 fields).
# Filtered to PAV rows whose parent Line Item is a bundle (Product/Service);
# the Option-Line PAVs go through OPTION_LINE_ATTRIBUTES_SOQL.
PRODUCT_ATTRIBUTE_VALUES_SOQL = """
SELECT Id,
       Apttus_Config2__LineItemId__c,
       APTS_HemeTestPerDay__c,
       APTS_DaysWeek__c,
       APTS_WeeksPerYear__c,
       APTS_ControlsDay__c,
       APTS_BFCtrlShiftsPerDay__c,
       APTS_A1CPerDay__c,
       APTS_IsIncludeA1CQC__c,
       APTS_StartupShutdownperday__c,
       APTS_BFMonth__c,
       APTS_HPCPerMonth__c,
       APTS_Repeats__c,
       APTS_ReflexLowWBC__c,
       APTS_ReflexPLT__c,
       APTS_ReflexWPC__c,
       Whole_Blood__c,
       APTS_ReviewRate__c,
       Review_Rate_UD10__c,
       APTS_CBC1__c,
       APTS_PercentageRetics__c,
       APTS_CBCDiffWPC__c,
       APTS_CBCDiff1__c,
       APTS_UAMicrosPerDay__c,
       APTS_UFBackgroundChecksPerday__c,
       APTS_UAMicroAntiCarryoverPerday__c,
       APTS_UFSleepRecoveryPerDay__c,
       APTS_UAStripsPerDay__c,
       APTS_9AStripsPerday__c,
       APTS_11AStripsPerday__c,
       APTS_10SStripsPerday__c,
       APTS_12SStripsPerday__c,
       APTS_UCSleepRecoveryPerDay__c,
       APTS_UCBackgroundChecks__c,
       APTS_UDSleepRecoveryPerDay__c,
       APTS_UDBackgroundChecks__c,
       APTS_ESRPerDay__c,
       APTS_ModesOfOperation__c,
       APTS_staintype__c,
       APTS_csfmonth__c,
       APTS_dayspermonth__c,
       APTS_csfbackgroundcheck__c,
       Hours_Day__c,
       QC_Run_on_Unused_Analyser__c,
       fourmL_Cups_used_for_QC_Deficient_Plasma__c,
       SLD_Mini_Cups_for_QC_Deficient_Plamsa__c,
       SLD_Micro_Cup_for_QC_Deficient_Plamsa__c,
       Rinse_Probes__c,
       Shutdowns__c,
       Analysis_Starts__c,
       Derived_Fbg_Used__c,
       Run_All_in_Micro_Mode__c,
       Refrigerate_Reagents__c,
       Refrigerate_Routine_QC__c,
       APTS_BackupUnit__c,
       FOB_Tests_Day__c,
       CALPRO_Tests_Day__c
FROM   Apttus_Config2__ProductAttributeValue__c
WHERE  Apttus_Config2__LineItemId__r.Apttus_Config2__ConfigurationId__c = '{config_id}'
       AND Apttus_Config2__LineItemId__r.Apttus_Config2__LineType__c = 'Product/Service'
ORDER BY Apttus_Config2__LineItemId__r.Apttus_Config2__LineNumber__c ASC
""".strip()


# ---------------------------------------------------------------------------
# Writes - mirror the 4 Save Maps. Expressed as dicts of
#   {sobject_name: [writable_field_api_names]}
# Values come from the in-memory OpExData object at save time.
# ---------------------------------------------------------------------------

# Save Map: Bundle Line SM  →  writes PricingStatus on bundle Line Items.
BUNDLE_LINE_WRITABLE_FIELDS = [
    "Apttus_Config2__PricingStatus__c",
]

# Save Map: Option Line SM  →  writes Quantity + PricingStatus on option Line Items.
OPTION_LINE_WRITABLE_FIELDS = [
    "Apttus_Config2__Quantity__c",
    "Apttus_Config2__PricingStatus__c",
]

# Save Map: Pricing Option Line SM  →  writes Quantity (mirrored from Option Line).
PRICING_OPTION_LINE_WRITABLE_FIELDS = [
    "Apttus_Config2__Quantity__c",
]

# Save Map: Product Config SM  →  writes the OPEX_Completed flag on the root record.
PRODUCT_CONFIG_WRITABLE_FIELDS = [
    "APTS_OPEX_Completed__c",
]
