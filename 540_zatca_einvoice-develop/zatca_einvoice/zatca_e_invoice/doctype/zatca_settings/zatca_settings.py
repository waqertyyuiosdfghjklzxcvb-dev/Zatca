# Copyright (c) 2023, Furqan Asghar and contributors
# For license information, please see license.txt
import os
import re
from subprocess import call
import requests
import json
import base64
import frappe
from frappe import _
from frappe.utils import encode, cstr, cint, nowdate
from frappe.model.document import Document
from frappe.core.api.file import create_new_folder

from base64 import b64encode, b64decode
from bs4 import BeautifulSoup
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import Encoding, load_pem_private_key
from cryptography.x509.oid import NameOID
from cryptography.x509 import ObjectIdentifier, load_der_x509_certificate
from zatca_einvoice.install import (
	KSA_TAXES
)
from erpnext.setup.setup_wizard.operations.taxes_setup import from_detailed_data, simple_to_detailed
from frappe.model.naming import make_autoname


class ZATCASettings(Document):
	def __init__(self, *args, **kwargs):
			super().__init__(*args, **kwargs)
			self.folder = get_folder("Home", "Zatca Files")

	def validate(self):
		self.validate_organization_identifier()
		self.validate_organization_unit_name()
		self.set_egs_serial_number()
		if not self.default_pih: 
			self.default_pih = get_default_pih()
	
	def after_insert(self):
		self.create_ksa_taxes()

	def validate_organization_identifier(self):
		if len(self.tax_id) != 15:
			frappe.throw(_("VAT Registration number must be 15 digit long"))

		if not (self.tax_id[0] == self.tax_id[-1] == "3"):
			frappe.throw(_("VAT Registration number must start and end with 3"))

	def validate_organization_unit_name(self):
		if self.tax_id[10] == "1" and len(self.organization_unit_name) != 10:
			frappe.throw(_("VAT Group Registration number must be 10 digit long"))

	def set_egs_serial_number(self):
		self.egs_serial_number = "1-erpnext zatca_einvoice|2-version-14|3-{0}".format(frappe.local.site)

	def create_ksa_taxes(self):
		country_wise_tax = simple_to_detailed(KSA_TAXES)
		from_detailed_data(self.organization_name, country_wise_tax)

	@frappe.whitelist()
	def zatca_reset(self):
		self.db_set("enabled", 0)
		self.db_set("current_pih", "")
		self.db_set("private_key_content", "")
		self.db_set("taxpayer_csr_b64encoded", "")
		self.db_set("compliance_request_id", "")
		self.db_set("compliance_secret", "")
		self.db_set("compliance_binary_security_token", "")
		self.db_set("production_request_id", "")
		self.db_set("production_secret", "")
		self.db_set("production_binary_security_token", "")
		self.db_set("standard_invoice", "")
		self.db_set("standard_debit_invoice", "")
		self.db_set("standard_credit_invoice", "")
		self.db_set("simplified_invoice", "")
		self.db_set("simplified_debit_invoice", "")
		self.db_set("simplified_credit_invoice", "")
	
	@frappe.whitelist()
	def generate_production_csid(self, otp):
		# self.generate_csr_and_private_key()
		self.generate_csr_and_public_private_key()
		if self.taxpayer_csr_b64encoded:
			self.get_compliance_csid(otp)
			if self.compliance_request_id and self.compliance_binary_security_token and self.compliance_secret and self.enabled:
				pass
				self.generate_invoices_and_check_compliance()
				self.get_production_csid()
			else:
				pass
		else:
			pass

	def generate_invoices_and_check_compliance(self):
		if self.invoice_type in ['1000', '1100']:
			standard_invoice = self.create_invoice("standard_invoice")
			standard_debit_invoice = self.create_invoice("standard_debit_invoice", is_debit_invoice=True, invoice_number=standard_invoice)
			standard_credit_invoice =self.create_invoice("standard_credit_invoice", is_credit_invoice=True, invoice_number=standard_invoice)

		if self.invoice_type in ['0100', '1100']:
			simplified_invoice = self.create_invoice("simplified_invoice")
			simplified_debit_invoice = self.create_invoice("simplified_debit_invoice", is_debit_invoice=True, invoice_number=simplified_invoice)
			simplified_credit_invoice = self.create_invoice("simplified_credit_invoice", is_credit_invoice=True, invoice_number=simplified_invoice)

	def create_invoice(self, invoice_type, is_debit_invoice=False, is_credit_invoice=False, invoice_number=None):
		sales_invoice = frappe.new_doc("Sales Invoice")

		sales_invoice.posting_date = nowdate()
		sales_invoice.due_date = nowdate()
		sales_invoice.zatca_compliance_check = 1

		sales_invoice.company = self.company
		if invoice_type in ["standard_invoice", "standard_debit_invoice", "standard_credit_invoice"]:
			sales_invoice.customer = self.customer_co
		elif invoice_type in ["simplified_invoice", "simplified_debit_invoice", "simplified_credit_invoice"]:
			sales_invoice.customer = self.customer
		if invoice_number:
			sales_invoice.is_return = is_credit_invoice
			sales_invoice.is_debit_note = is_debit_invoice
			sales_invoice.return_against = invoice_number
			sales_invoice.zatca_debit_credit_reason = "Debit Note testing" if is_debit_invoice else "Credit Note testing"

		rate = 2
		sales_invoice.append(
			"items",
			{
				"item_code": self.item,
				"qty": 2 if not sales_invoice.is_return else -1,
				"uom": "Nos",
				"stock_uom": "Nos",
				"conversion_factor": 1,
				"rate": rate/2 if sales_invoice.is_debit_note else rate,
				"income_account": self.income_account
			},
		)
		sales_invoice.name = make_autoname(sales_invoice.naming_series)
		sales_invoice.customer_address = self.customer_address
		sales_invoice.taxes_and_charges = self.taxes_and_charges
		sales_invoice.debit_to = self.debit_to
		sales_invoice.set_taxes()
		sales_invoice.calculate_taxes_and_totals()
		sales_invoice.compliance(compliance_test=True)
		sales_invoice.validate()
		sales_invoice.insert()
		self.db_set(invoice_type, cstr(sales_invoice.name))
		return sales_invoice.name

	def generate_csr_and_private_key(self):
		self.db_set("private_key_content", self.generate_private_key().decode())
		self.db_set("taxpayer_csr_b64encoded", self.generate_csr_str())

	def generate_csr_and_public_private_key(self):
		csr_config_file_field =  "csr_config_file"
		csr_config_file_name = "{0}-zatca-csr-config.cnf".format(self.tax_id)
		csr_config_content = get_csr_content(self.as_dict())
		self.db_set('csr_config_file_content', csr_config_content)
		csr_config_file_url = get_file_url(self, csr_config_content, csr_config_file_field, csr_config_file_name)
		self.db_set(csr_config_file_field, csr_config_file_url)

		private_key_field = "private_key_file"
		private_file_name = '{0}-zatca-private-key.pem'.format(self.tax_id)
		cmd ="openssl ecparam -name secp256k1 -genkey -noout -out {0}".format(private_file_name)
		private_key_content = get_open_ssl_output_content(cmd, private_file_name)
		self.db_set('private_key_content', private_key_content)
		private_key_url = get_file_url(self, private_key_content, private_key_field, private_file_name)
		self.db_set(private_key_field, private_key_url)

		public_key_field = "public_key_file"
		public_file_name = '{0}-zatca-public-key.pem'.format(self.tax_id)
		cmd="openssl ec -in {0} -pubout -conv_form compressed -out {1}".format(private_file_name, public_file_name)
		public_key_content = get_open_ssl_output_content(cmd, public_file_name)
		self.db_set('public_key_content', public_key_content)
		public_key_url = get_file_url(self, public_key_content, public_key_field, public_file_name)
		self.db_set(public_key_field, public_key_url)

		taxpayer_csr_field = "taxpayer_csr_file"
		taxpayer_csr_file_name = '{0}-zatca-taxpayer.csr'.format(self.tax_id)
		cmd="openssl req -new -sha256 -key {0} -extensions v3_req -config {1} -out {2}".format(private_file_name, csr_config_file_name, taxpayer_csr_file_name)
		taxpayer_csr_content = get_open_ssl_output_content(cmd, taxpayer_csr_file_name)
		self.db_set('taxpayer_csr_content', taxpayer_csr_content)
		taxpayer_csr_url = get_file_url(self, taxpayer_csr_content, taxpayer_csr_field, taxpayer_csr_file_name)
		self.db_set(taxpayer_csr_field, taxpayer_csr_url)

		taxpayer_csr_b64_field = "taxpayer_csr_b64encoded"
		taxpayer_csr_b64_file_name = 'zatca-taxpayerCSRbase64Encoded3.txt'
		cmd="openssl base64 -in {0} -out {1}".format(taxpayer_csr_file_name, taxpayer_csr_b64_file_name)
		taxpayer_csr_b64_content = get_open_ssl_output_content(cmd, taxpayer_csr_b64_file_name)
		taxpayer_csr_b64_content = taxpayer_csr_b64_content.replace("\n","").replace("\r","")
		self.db_set(taxpayer_csr_b64_field, taxpayer_csr_b64_content)

		# self.pih = get_default_pih()

	def generate_private_key(self):
		private_key = ec.generate_private_key(ec.SECP256K1, default_backend())

		return private_key.private_bytes(
			encoding=serialization.Encoding.PEM,
			format=serialization.PrivateFormat.TraditionalOpenSSL,
			encryption_algorithm=serialization.NoEncryption()
		)

	def generate_csr_str(self):
		"""
			Return s string representation of a ZATCA compliant CSR that will be sent to the Compliance API in order to get back
			a signed X509 certificate
		"""

		ZATCA_URLS = {
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/core": "prod",
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal": "sandbox",
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation": "preprod",
		}

		CERT_TEMPLATE_NAME = {
			"prod": b"\x0c\x12ZATCA-Code-Signing",
			"sandbox": b"\x13\x15PREZATCA-Code-Signing",
			"preprod": b"\x13\x15PREZATCA-Code-Signing",
		}
		builder = x509.CertificateSigningRequestBuilder()
		subject_names = (
			# Country Name
			(NameOID.COUNTRY_NAME, self.country_code),
			# Organization Unit Name
			(NameOID.ORGANIZATIONAL_UNIT_NAME, self.organization_unit_name),
			# Organization Name
			(NameOID.ORGANIZATION_NAME, self.organization_name),
			# Subject Common Name
			(NameOID.COMMON_NAME, self.common_name),
			# Organization Identifier
			# (ObjectIdentifier("2.5.4.97"), self.tax_id),
			(NameOID.USER_ID, self.tax_id),
			# State/Province Name
			# (NameOID.STATE_OR_PROVINCE_NAME, self.state_id),
			# # Locality Name
			# (NameOID.LOCALITY_NAME, self.city),
		)
		# The CertificateSigningRequestBuilder instances are immutable, which is why everytime we modify one,
		# we have to assign it back to itself to keep track of the changes
		builder = builder.subject_name(x509.Name([
			x509.NameAttribute(n[0], u"%s" % n[1]) for n in subject_names
		]))

		x509_alt_names_extension = x509.SubjectAlternativeName([
			x509.DirectoryName(x509.Name([
				# EGS Serial Number. Manufacturer or Solution Provider Name, Model or Version and Serial Number.
				# To be written in the following format: "1-... |2-... |3-..."
				x509.NameAttribute(ObjectIdentifier("2.5.4.4"), self.egs_serial_number),
				# x509.NameAttribute(NameOID.SERIAL_NUMBER, self.egs_serial_number),
				# Organisation Identifier (UID)
				x509.NameAttribute(NameOID.USER_ID, self.tax_id),
				# Invoice Type. 4-digit numerical input using 0 & 1
				x509.NameAttribute(NameOID.TITLE, self.invoice_type),
				# Location
				x509.NameAttribute(NameOID.STREET_ADDRESS, self.address_display),
				# x509.NameAttribute(ObjectIdentifier("2.5.4.26"), self.address_display),
				# Industry
				# x509.NameAttribute(ObjectIdentifier("2.5.4.15"), self.industry),
				x509.NameAttribute(NameOID.BUSINESS_CATEGORY, self.industry),
			]))
		])

		x509_extensions = (
			# Add Certificate template name extension
			(x509.UnrecognizedExtension(ObjectIdentifier("1.3.6.1.4.1.311.20.2"), CERT_TEMPLATE_NAME[ZATCA_URLS[self.base_url]]), False),
			# Add alternative names extension
			(x509_alt_names_extension, False),
		)

		for ext in x509_extensions:
			builder = builder.add_extension(ext[0], critical=ext[1])

		private_key = load_pem_private_key(self.private_key_content.encode(), password=None, backend=default_backend())
		request = builder.sign(private_key, hashes.SHA256(), default_backend())

		return b64encode(request.public_bytes(Encoding.PEM)).decode()

	def check_compliance(self, invoices):
		if self.invoice_type == "1000":
			self.process_standard_invoices(invoices)
		
		elif self.invoice_type == "0100":
			self.process_simplified_invoices(invoices)

		elif self.invoice_type == "1100":
			self.process_standard_invoices(invoices)
			self.process_simplified_invoices(invoices)

	def process_standard_invoices(self, invoices):
		standard_invoice = invoices.get("standard_invoice")
		standard_debit_invoice = invoices.get("standard_debit_invoice")
		standard_credit_invoice = invoices.get("standard_credit_invoice")

		if not standard_invoice:
			frappe.throw(_("Please set Standard Invoice"))

		if not standard_debit_invoice:
			frappe.throw(_("Please set Standard Debit Invoice"))

		if not standard_credit_invoice:
			frappe.throw(_("Please set Standard Credit Invoice"))

		self.process_invoice(standard_invoice)
		self.process_invoice(standard_debit_invoice)
		self.process_invoice(standard_credit_invoice)

	def process_simplified_invoices(self, invoices):
		simplified_invoice = invoices.get("simplified_invoice")
		simplified_debit_invoice = invoices.get("simplified_debit_invoice")
		simplified_credit_invoice = invoices.get("simplified_credit_invoice")

		if not simplified_invoice:
			frappe.throw(_("Please set Standard Invoice"))

		if not simplified_debit_invoice:
			frappe.throw(_("Please set Standard Debit Invoice"))

		if not simplified_credit_invoice:
			frappe.throw(_("Please set Standard Credit Invoice"))

		self.process_invoice(simplified_invoice)
		self.process_invoice(simplified_debit_invoice)
		self.process_invoice(simplified_credit_invoice)

	def process_invoice(self, invoice_name):
		invoice = frappe.get_doc("Sales Invoice", invoice_name)
		invoice.compliance(compliance_test=True)

	def get_compliance_csid(self, otp):
		if not self.taxpayer_csr_b64encoded:
			frappe.throw("Missing Taxpayer CSR B64encoded")
		
		header={
			"OTP": otp,
			"Accept-Version":"V2",
			"accept": "application/json",
			"Content-Type": "application/json",
		}

		data = {"csr": self.taxpayer_csr_b64encoded}
		url = "{0}/{1}".format(self.base_url, "compliance")
		response = self._post_request(url=url, headers=header, data=data)
		if response.ok:
			self._set_compliance_data(response, "compliance")
			self.db_set("enabled", 1)
		else:
			self._handle_error_response(response, "Getting compliance CSID", "compliance")
			self.db_set("enabled", 0)
	
	def get_production_csid(self):
		if not self.compliance_request_id:
			frappe.throw("Missing Compliance Request ID")

		if not self.compliance_binary_security_token:
			frappe.throw("Missing Compliance Binary Security Token")

		if not self.compliance_secret:
			frappe.throw("Missing Compliance Secret")

		data_auth = bytes("{0}:{1}".format(self.compliance_binary_security_token, self.compliance_secret), "utf-8")
		base64_encoded_data_auth = b64encode(data_auth)
		base64_decoded_data_auth = base64_encoded_data_auth.decode("utf-8")

		header={
			"Accept" :"application/json",
			"Authorization" : "Basic " + base64_decoded_data_auth,
			"Content-Type":"application/json",
			"Accept-Version":"V2"
		}

		data = {"compliance_request_id": self.compliance_request_id}
		url = "{0}/{1}".format(self.base_url, "production/csids")
		response = self._post_request(url=url, headers=header, data=data)
		if response.ok:
			self._set_compliance_data(response, "production")
			self.db_set("enabled", 1)
		else:
			self._handle_error_response(response, "Getting production CSID", "production")
			self.db_set("enabled", 0)

	@frappe.whitelist()
	def renew_production_csid(self, otp):
		if not self.production_binary_security_token:
			frappe.throw("Missing Production Binary Security Token")

		if not self.production_secret:
			frappe.throw("Missing Production Secret")

		auth = bytes("{0}:{1}".format(self.production_binary_security_token, self.production_secret), "utf-8")
		base64_encoded_auth = b64encode(auth)
		base64_encoded_auth = base64_encoded_auth.decode("utf-8")

		header={
			"Accept" :"application/json",
			"OTP": otp,
			"Authorization" : "Basic " + base64_encoded_auth,
			"Content-Type":"application/json",
			"Accept-Version":"V2"
		}

		data = {"csr": self.taxpayer_csr_b64encoded}
		url = "{0}/{1}".format(self.base_url, "production/csids")
		response = self._patch_request(url=url, headers=header, data=data)
		if response.ok:
			self._set_compliance_data(response, "production")
			self.db_set("enabled", 1)
		else:
			self._handle_error_response(response, "Getting Renew Production CSID", "production")
			self.db_set("enabled", 0)

	def _post_request(self, url, headers, data):
		response = requests.post(url=url, headers=headers, data=json.dumps(data))
		return response

	def _patch_request(self, url, headers, data):
		response = requests.patch(url=url, headers=headers, data=json.dumps(data))
		return response

	def _handle_error_response(self, response, action, prefix):
		self.db_set("{0}_request_id".format(prefix), "")
		self.db_set("{0}_binary_security_token".format(prefix), "")
		self.db_set("{0}_secret".format(prefix), "")

		if response.status_code == 400:
			frappe.msgprint(f"<b>Error:</b> {response.text} while {action}<br><b>Status Code:</b> 400")
		else:
			error_msg = response.text or response.reason or f"Could not get {prefix} credentials"
			frappe.msgprint(f"<b>Error:</b> {error_msg} while {action}<br><b>Status Code:</b> {response.status_code}")

	def _set_compliance_data(self, response, prefix):
		resp = response.json()
		request_id = resp.get("requestID")
		disposition_message = resp.get("dispositionMessage")
		binary_security_token = resp.get("binarySecurityToken")
		secret = resp.get("secret")
		self.db_set("{0}_request_id".format(prefix), request_id)
		self.db_set("{0}_binary_security_token".format(prefix), binary_security_token)
		self.db_set("{0}_secret".format(prefix), secret)


def get_folder(parent, folder):
    """Make sure the folder exists and return it's name."""
    """
    Home/Zatca Files
    doctype_folder = create_folder(_(doctype), "Home")
    title_folder = create_folder(title, doctype_folder)
    """
    new_folder_name = "/".join([parent, folder])

    if not frappe.db.exists("File", new_folder_name):
        create_new_folder(folder, parent)

    return new_folder_name


def get_csr_content(doc):
	if doc.get('address_display'):
		soup = BeautifulSoup(doc['address_display'], "html.parser")
		address_display = soup.get_text()
		address_display = re.sub('\s+', ' ', address_display).strip()
		# frappe.msgprint(address_display)
		# frappe.msgprint(doc['address_display'])
		doc['address_display'] = address_display
	
	if doc.base_url:
		template_url_mapping = {
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/core": "ZATCA-Code-Signing",
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal": "PREZATCA-Code-Signing",
			"https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation": "PREZATCA-Code-Signing",
		}
		doc['cert_template_name'] = template_url_mapping[doc.base_url]

	csr_config_template = "public/templates/csrconfig/csr-config-template.txt"
	return frappe.render_template(csr_config_template, context={'doc':doc}, is_path=True)


def get_file_url(doc, content, field, filename):
	if doc.get(field):
		file = frappe.qb.DocType("File")
		existing_csr_config_file = (
			frappe.qb.from_(file)
			.select(file.name)
			.where(
				(file.attached_to_doctype == doc.doctype) & 
				(file.attached_to_name == doc.name) & 
				(file.attached_to_field == field)
			)
			.run(as_dict=True)
		)
		for d in existing_csr_config_file:
			frappe.delete_doc("File", d.name)

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": filename,
			"is_private": 1,
			"folder": doc.folder ,
			"content": content,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"attached_to_field": field,
		}
	)
	file.insert()

	return file.file_url


def get_open_ssl_output_content(cmd, file_name):
	content = None
	cwd = os.getcwd()
	path =  os.path.join(os.path.realpath(frappe.get_site_path()), "private", 'files')
	os.chdir(path)
	file_path = path + "/" + file_name
	call(cmd, shell=True)
	os.chdir(cwd)

	if os.path.exists(file_path):
		with open(encode(file_path), mode="rb") as f:
			content = f.read().decode()
		os.remove(file_path)

	return content

def get_default_pih(sand_box=False):
	return "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="
