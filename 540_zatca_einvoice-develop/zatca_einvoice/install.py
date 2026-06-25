import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


PAYMENT_MEANS_CODE = {
	'bank': 42,
	'card': 48,
	'cash': 10,
	'transfer': 30,
	'unknown': 1
}

SCHEME_MAP = {
	"Tax Identification Number": "TIN",
	"Commercial Registration number": "CRN",
	"MOMRAH license": "MOM",
	"MHRSD license": "MLS",
	"700 Number": "700",
	"MISA license": "SAG",
	"National ID": "NAT",
	"GCC ID": "GCC",
	"Iqama Number": "IQA",
	"Passport ID": "PAS",
	"Other OD": "OTH",
}

SCHEME_MAP_PRIORITY = {
	"TIN": 11,
	"CRN": 10,
	"MOM": 9,
	"MLS": 8,
	"700": 7,
	"SAG": 6,
	"NAT": 5,
	"GCC": 4,
	"IQA": 3,
	"PAS": 2,
	"OTH": 1
}

TAX_CATEGORIES = [
	{
		"title": "S",
		"description_en": "Standard rate",
		"description_ar": "التوريدات الخاضعة للضريبة"
	},
	{
		"title": "O",
		"description_en": "Services outside scope of tax / Not subject to VAT",
		"description_ar": "التوريدات الخاضعة للضريبة"
	},
	{
		"title": "E",
		"description_en": "Exempt from Tax",
		"description_ar": "التوريدات المعفاة"
	},
	{
		"title": "Z",
		"description_en": "Zero rated goods",
		"description_ar": "التوريدات الخاضعة  لنسبة الصفر"
	}
]

EXEMPTED_TAX_CODES = {
	"VATEX-SA-29": "Financial services mentioned in Article29 of the VAT Regulations",
	"VATEX-SA-29-7": "Life insurance services mentioned in Article 29 of the VAT Regulations",
	"VATEX-SA-30": "Real estate transactions mentioned in Article 30 of the VAT Regulations"
}

ZERO_RATED_TAX_CODES = {
	"VATEX-SA-32": "Export of goods",
	"VATEX-SA-33": "Export of services",
	"VATEX-SA-34-1": "The international transport of Goods",
	"VATEX-SA-34-2": "international transport of passengers",
	"VATEX-SA-34-3": "services directly connected and incidental to a Supply of international passenger transport",
	"VATEX-SA-34-4": "Supply of a qualifying means of transport",
	"VATEX-SA-34-5": "Any services relating to Goods orpassenger transportation, as defined in article twenty five of these Regulations",
	"VATEX-SA-35": "Medicines and medical equipment",
	"VATEX-SA-36": "Qualifying metals",
	"VATEX-SA-EDU": "Private education to citizen",
	"VATEX-SA-HEA": "Private healthcare to citizen",
	"VATEX-SA-MLTRY": "supply of qualified military goods"
}

OUTSIDE_OF_SCOPE_TAX_CODES = {
	"VATEX-SA-OOS": "Reason is free text, to be provided by the taxpayer on case to case basis."
}

KSA_TAXES = {
	"KSA VAT 15%": {
		"account_name": "VAT 15%",
		"tax_rate": 15.00
	},
	"KSA VAT 5%": {
		"account_name": "VAT 5%",
		"tax_rate": 5.00
	},
	"KSA VAT Zero": {
		"account_name": "VAT Zero",
		"tax_rate": 0.00
	},
	"KSA VAT Exempted": {
		"account_name": "VAT Exempted",
		"tax_rate": 0.00
	},
	"KSA Excise 50%": {
		"account_name": "Excise 50%",
		"tax_rate": 50.00
	},
	"KSA Excise 100%": {
		"account_name": "Excise 100%",
		"tax_rate": 100.00
	}
}

def after_install():
	create_custom_fields(get_custom_fields())
	create_tax_categories(TAX_CATEGORIES)
	create_seller_identification_scheme(SCHEME_MAP)


def before_uninstall():
	delete_custom_fields(get_custom_fields())


def create_tax_categories(tax_categories):
	for tax_category in tax_categories:
		if not frappe.db.exists("Tax Category", tax_category.get("title")):
			tax_category["doctype"] = "Tax Category"
			tax_category = frappe.get_doc(tax_category).insert()
		else:
			doc = frappe.get_doc("Tax Category", tax_category.get("title"))
			doc.update(tax_category).save()

		# Creating Exempt from Tax: E
	create_zatca_extended_tax_categories("E", EXEMPTED_TAX_CODES)

	# Creating Exempt from Tax: Z
	create_zatca_extended_tax_categories("Z", ZERO_RATED_TAX_CODES)

	# Creating Exempt from Tax: O
	create_zatca_extended_tax_categories("O", OUTSIDE_OF_SCOPE_TAX_CODES)


def create_seller_identification_scheme(scheme_map):
	for scheme_name, scheme_code in scheme_map.items():
		if not frappe.db.exists("Zatca Tax Identification Scheme", scheme_name):
			frappe.get_doc(
				{
					"doctype": "Zatca Tax Identification Scheme",
					"scheme_name": scheme_name,
					"scheme_code": scheme_code,
					"priority": SCHEME_MAP_PRIORITY.get(scheme_code)
				}
			).insert()

def create_zatca_extended_tax_categories(tax_category, tax_codes):
	for tax_code, en_description in tax_codes.items():
		data = {
			"tax_category": tax_category,
			"tax_code": tax_code,
			"description_en": en_description
		}
		if not frappe.db.exists("ZATCA Tax Category", tax_code):
			data["doctype"] = "ZATCA Tax Category"
			frappe.get_doc(data).insert()

		else:
			doc = frappe.get_doc("ZATCA Tax Category", tax_code)
			doc.update(data).save()


def delete_custom_fields(custom_fields):
	for doctype, fields in custom_fields.items():
		# print(doctype, fields)
		for field in fields:
			custom_field_name = frappe.db.get_value(
				"Custom Field", dict(dt=doctype, fieldname=field.get("fieldname"))
			)
			if custom_field_name:
				frappe.delete_doc("Custom Field", custom_field_name)

		frappe.clear_cache(doctype=doctype)


def get_custom_fields():
	customer_fields = [
		{
			"label": "Zatca Customer Tax ID",
			"fieldname": "zatca_customer_tax_id",
			"is_system_generated": 0,
			"fieldtype": "Table",
			"options": "Zatca Customer Tax ID",
			"insert_after": "tax_id"	
		},
		{
			"label": "Is Zatca Tax not Applicable",
			"fieldname": "is_zatca_tax_not_applicable", #delete this field
			"is_system_generated": 0,
			"fieldtype": "Check",
			"insert_after": "zatca_customer_tax_id"	
		}
	]
	sales_invoice_fields = [
		{
			"label": "Zatca",
			"fieldname": "zatca_tab",
			"is_system_generated": 0,
			"depends_on": "eval:doc.show_zatca_tab",
			"fieldtype": "Tab Break",
		},
		{
			"label": "Zatca Section",
			"fieldname": "zatca_section",
			"fieldtype": "Section Break",
			"is_system_generated": 0,
			"insert_after": "zatca_tab"
		},
		{
			"label": "KSA E-Invoicing QR",
			"fieldname": "ksa_einv_qr",
			"fieldtype": "Attach Image",
			"no_copy": 1,
			"hidden": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_section",
		},
		{
			"label": "Zatca Status",
			"fieldname": "zatca_status",
			"fieldtype": "Select",
			"options": "\nPending\nReported\nReported with warnings\nCleared\nCleared with warnings\nRejected\nOverdue",
			"no_copy": 1,
			"read_only": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "ksa_einv_qr",
		},
		{
			"label": "Zatca Type Code",
			"fieldname": "zatca_type_code",
			"fieldtype": "Select",
			"options": "\n381\n383\n386\n388",
			"no_copy": 1,
			"read_only": 1,
			"in_list_view": 1,
			"in_standard_filter": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_status",
		},
		{
			"label": "Credit/Debit Note Reason",
			"fieldname": "zatca_debit_credit_reason",
			"fieldtype": "Small Text",
			"depends_on": "eval:doc.is_return || doc.is_debit_note",
			"mandatory_depends_on": "eval:doc.is_return || doc.is_debit_note",
			"description": "Debit and credit note (invoice type code (BT-3) is equal to 383 or 381) must contain the reason (KSA-10) for this invoice type issuing.",
			"no_copy": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_type_code"
		},
		{
			"label": "Zatca Clearance Time",
			"fieldname": "zatca_clearing_time",
			"fieldtype": "Datetime",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_debit_credit_reason"
		},
		{
			"label": "Zatca Reporting Time",
			"fieldname": "zatca_reporting_time",
			"fieldtype": "Datetime",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_clearing_time"
		},
		{
			"label": "Simplified Tax Invoice",
			"fieldname": "zatca_simplified_tax_invoice",
			"fieldtype": "Check",
			"no_copy": 1,
			"read_only": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_reporting_time"
		},
		{
			"fieldname": "colbreak_zatca_1",
			"fieldtype": "Column Break",
			"is_system_generated": 0,
			"insert_after": "zatca_simplified_tax_invoice"
		},
		{
			"label": "Universal ID",
			"fieldname": "zatca_uuid",
			"fieldtype": "Data",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "colbreak_zatca_1",
		},
		{
			"label": "Invoice Hash",
			"fieldname": "zatca_hash",
			"fieldtype": "Data",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_uuid",
		},
		{
			"label": "Zatca PIH",
			"fieldname": "zatca_pih",
			"fieldtype": "Data",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_hash"
		},
		{
			"label": "Zatca Compliance Check",
			"fieldname": "zatca_compliance_check",
			"fieldtype": "Check",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_section"
		},

		{
			"fieldname": "zatca_section_2",
			"fieldtype": "Section Break",
			"is_system_generated": 0,
			"insert_after": "zatca_pih"
		},
		{
			"label": "Zatca Warning Message",
			"fieldname": "zatca_warnings",
			"fieldtype": "Text",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_section_2"
		},
		{
			"label": "Zatca Error Message",
			"fieldname": "zatca_errors",
			"fieldtype": "Text",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_warnings"
		},
		{
			"fieldname": "colbreak_zatca_2",
			"fieldtype": "Column Break",
			"is_system_generated": 0,
			"insert_after": "zatca_errors"
		},
		{
			"label": "Zatca Info Message",
			"fieldname": "zatca_info",
			"fieldtype": "Text",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "colbreak_zatca_2"
		},
		{
			"label": "QR Code Text",
			"fieldname": "zatca_qr_code_text",
			"fieldtype": "Long Text",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_info"
		},
		{
			"fieldname": "zatca_section_3",
			"fieldtype": "Section Break",
			"is_system_generated": 0,
			"insert_after": "zatca_qr_code_text"
		},
		{
			"label": "Invoice XML Content",
			"fieldname": "zatca_invoice_xml_content",
			"fieldtype": "Code",
			"no_copy": 1,
			"read_only": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_section_3"
		},
		{
			"label": "Details",
			"fieldname": "details",
			"fieldtype": "Tab Break",
			"is_system_generated": 0,
			"insert_after": "zatca_invoice_xml_content"
		},
		{
			"label": "Zatca Compliance Test",
			"fieldname": "zatca_compliance_test",
			"fieldtype": "Select",
			"options": "\nStandard Invoice\nStandard Debit Invoice\nStandard Credit Invoice\nSimplified Invoice\nSimplified Debit Invoice\nSimplified Credit Invoice", #https://zatca.gov.sa/ar/E-Invoicing/SystemsDevelopers/Documents/20230519_ZATCA_Electronic_Invoice_XML_Implementation_Standard_%20vTrack.pdf page 31
			"description": "Testing Invoice for OnBoarding.",
			"no_copy": 1,
			"allow_on_submit": 1,
			"is_system_generated": 0,
			"insert_after": "company_tax_id",
		},
		{
			"label": "Show Zatca Tab",
			"fieldname": "show_zatca_tab",
			"fieldtype": "Check",
			"allow_on_submit": 1,
			"no_copy": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_compliance_test",
		}
	]

	tax_category_fields = [
		{
			"label": "Zatca Section",
			"fieldname": "zatca_section",
			"is_system_generated": 0,
			"fieldtype": "Section Break",
		},
		{
			"label": "Description En",
			"fieldname": "description_en",
			"fieldtype": "Data",
			"in_list_view": 1,
			"is_system_generated": 0,
			"insert_after": "zatca_section"
		},
		{
			"label": "Description Ar",
			"fieldname": "description_ar",
			"fieldtype": "Data",
			"in_list_view": 1,
			"is_system_generated": 0,
			"insert_after": "description_en"
		},
		{
			"fieldname": "zatca_section_1",
			"fieldtype": "Section Break",
			"is_system_generated": 0,
			"insert_after": "description_ar"
		},
	]

	tax_template_fields = [
		{
			"label": "ZATCA Tax Category",
			"fieldname": "zatca_tax_category",
			"fieldtype": "Link",
			"options": "ZATCA Tax Category",
			"is_system_generated": 0,
			"insert_after": "tax_category"
		},
		{
			"label": "Description En",
			"fieldname": "description_en",
			"fieldtype": "Data",
			"is_system_generated": 0,
			"fetch_from": "zatca_tax_category.description_en",
			"insert_after": "zatca_tax_category"
		},
		{
			"label": "Description Ar",
			"fieldname": "description_ar",
			"fieldtype": "Data",
			"is_system_generated": 0,
			"fetch_from": "zatca_tax_category.description_ar",
			"insert_after": "description_en"
		}
	]

	address_fields = [
		{
			"label": "Subdivision",
			"fieldname": "subdivision",
			"is_system_generated": 0,
			"fieldtype": "Select",
			"options": "Makkah\nRiyadh\nEastern\nMadinah\nAl Baha\nAl Jawf\nNorthern Borders",
			"insert_after": "state"
		},
		{
			"label": "Building Number",
			"fieldname": "building_number",
			"fieldtype": "Data",
			"is_system_generated": 0,
			"insert_after": "address_line2"
		},
		{
			"label": "Plot Number",
			"fieldname": "plot",
			"fieldtype": "Data",
			"is_system_generated": 0,
			"insert_after": "building_number"
		},
		{
			"label": "Address in Arabic",
			"fieldname": "address_in_arabic",
			"fieldtype": "Small Text",
			"is_system_generated": 0,
			"insert_after": "plot"
		}
	]

	invoice_item_fields = [
		dict(
			fieldname="tax_code",
			label="Tax Code",
			fieldtype="Read Only",
			# fetch_from="item_code.tax_code",
			insert_after="description",
			allow_on_submit=1,
			print_hide=1,
		),
		dict(
			fieldname="tax_rate",
			label="Tax Rate",
			fieldtype="Float",
			insert_after="tax_code",
			print_hide=1,
			hidden=1,
			read_only=1,
		),
		dict(
			fieldname="tax_amount",
			label="Tax Amount",
			fieldtype="Currency",
			insert_after="tax_rate",
			print_hide=1,
			hidden=1,
			read_only=1,
			options="currency",
		),
		dict(
			fieldname="total_amount",
			label="Total Amount",
			fieldtype="Currency",
			insert_after="tax_amount",
			print_hide=1,
			hidden=1,
			read_only=1,
			options="currency",
		),
	]

	is_zero_rated = dict(
		fieldname="is_zero_rated",
		label="Is Zero Rated",
		fieldtype="Check",
		# fetch_from="item_code.is_zero_rated",
		insert_after="description",
		print_hide=1,
	)
	is_exempt = dict(
		fieldname="is_exempt",
		label="Is Exempt",
		fieldtype="Check",
		# fetch_from="item_code.is_exempt",
		insert_after="is_zero_rated",
		print_hide=1,
	)
	return {
		"Customer": customer_fields,
		"Address": address_fields,
		"Sales Invoice": sales_invoice_fields,
		"Sales Invoice Item": invoice_item_fields + [is_zero_rated, is_exempt],
		"Tax Category": tax_category_fields,
		"Sales Taxes and Charges Template": tax_template_fields
	}