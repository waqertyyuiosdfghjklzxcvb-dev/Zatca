import json
from lxml import etree
from hashlib import sha256
from base64 import b64encode, b64decode
from datetime import datetime
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import uuid
from datetime import datetime
from cryptography.x509 import load_der_x509_certificate
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

import frappe
from frappe import _
from frappe.utils import cstr, flt, now, get_datetime
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
from zatca_einvoice.install import (
	EXEMPTED_TAX_CODES, ZERO_RATED_TAX_CODES, 
	OUTSIDE_OF_SCOPE_TAX_CODES, SCHEME_MAP
)


import requests
import logging
import os

# Setup custom logger
logger = logging.getLogger("doctypecode_logger")
logger.setLevel(logging.DEBUG)
# Avoid adding multiple handlers if already added
if not logger.handlers:
    log_file_path = os.path.join(frappe.get_site_path(), "logs", "doctypecode_debug.log")
    handler = logging.FileHandler(log_file_path)
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)


class CustomSalesInvoice(SalesInvoice):
	def validate(self):
		logger.info("🔍 Enter in validate")
		super(SalesInvoice, self).validate()

		if not self.is_new():

			if self.zatca_compliance_check and self.zatca_compliance_check == 1:
				self.compliance()
			else:
				logger.info("Skipping compliance for Real invoices only")

	#		self.compliance()
			self.set_zatca_status()


	def before_submit(self):
		zatca = frappe.db.get_value("ZATCA Settings",{"organization_name": self.company} , ["zatca_invoice_posting_mechanism", "enabled"], as_dict=True)
		if zatca.zatca_invoice_posting_mechanism == "Submit Event" and zatca.enabled:
			self.zatca_invoice_posting()
			if self.zatca_errors:
				frappe.throw(_("Cannot submit due to {}".format(self.zatca_errors)))

	@frappe.whitelist()
	def zatca_invoice_posting(self):
		# Log initial value
		logger.info(f"🔍 zatca_simplified_tax_invoice (before set): {self.zatca_simplified_tax_invoice}")

		# First set simplified/standard based on customer type
		self.set_type_based_on_customer()

		logger.info(f"🔍 zatca_simplified_tax_invoice (after set): {self.zatca_simplified_tax_invoice}")

		# if self.zatca_simplified_tax_invoice:
		# 	logger.info("🔍 Enter in reporting")
		# 	self.reporting_clearance("reporting")
		# 	self.zatca_clearing_time = now()
		# 	self.zatca_reporting_time = ""
		# else:
		# 	logger.info("🔍 Enter in clearance")
		# 	self.reporting_clearance("clearance")
		# 	self.zatca_reporting_time = now()
		# 	self.zatca_clearing_time = ""

		if self.zatca_simplified_tax_invoice:
			logger.info("🔍 Enter in reporting")
			self.reporting_clearance("reporting")
			self.zatca_reporting_time = now()
			self.zatca_clearing_time = ""
		else:
			logger.info("🔍 Enter in clearance")
			self.reporting_clearance("clearance")
			self.zatca_clearing_time = now()
			self.zatca_reporting_time = ""


		self.set_zatca_status()
	
	# def zatca_invoice_posting(self):
	# 	logger.info(f"🔍 zatca_simplified_tax_invoice value: {self.zatca_simplified_tax_invoice}")
		 
   	# 	#First set simplified/standard based on customer type
    # 	self.set_type_based_on_customer()
     
	# 	if self.zatca_simplified_tax_invoice:
	# 		logger.info("🔍 Enter in reporting")

	# 		self.reporting_clearance("reporting")
	# 		self.zatca_clearing_time = now()
	# 		self.zatca_reporting_time = ""
	# 	else:
	# 		logger.info("🔍 Enter in clearance")

	# 		self.reporting_clearance("clearance")
	# 		self.zatca_reporting_time = now()
	# 		self.zatca_clearing_time = ""
		
	# 	self.set_zatca_status()

	def reporting_clearance(self, endpoint):
		self.generate_xml(for_compliance=False)
		settings = frappe.get_doc("ZATCA Settings",{"organization_name": self.company})
		if not settings.enabled:
			frappe.msgprint(_("ZATCA settings is disabled for Company {0}".format(self.company)), "red")
			return

		endpoint = "invoices/{0}/single".format(endpoint)
		url = "{0}/{1}".format(settings.base_url, endpoint)
		encoded = b64encode(self.zatca_invoice_xml_content.encode("utf-8")).decode("utf-8")
		data = {"invoiceHash": self.zatca_hash ,"uuid": self.zatca_uuid,"invoice":encoded}

		data_auth = bytes("{0}:{1}".format(settings.production_binary_security_token, settings.production_secret), "utf-8")
		base64_encoded_data_auth = b64encode(data_auth)
		base64_decoded_data_auth = base64_encoded_data_auth.decode("utf-8")

		header = {
			"accept": "application/json",
			"Accept-Version":"V2",
			"Content-Type": "application/json",
			"Accept-Language": "en",
			"Authorization" : "Basic " + base64_decoded_data_auth,
		}
		if endpoint == "reporting":
			header["Clearance-Status"] = "1"

		response = settings._post_request(url=url, headers=header, data=data)
		self.process_response(response, endpoint)
		if not self.zatca_errors:
			self.update_pih(update=True)
		

	@frappe.whitelist()
	def compliance(self, compliance_test=False):
		self.generate_xml(for_compliance=True)
		settings = frappe.get_doc("ZATCA Settings",{"organization_name": self.company})
		if not settings.enabled:
			frappe.msgprint(_("ZATCA settings is disabled for Company {0}".format(self.company)), "red")
			return

		if not self.zatca_invoice_xml_content:
			frappe.throw(_("XML Content not found, kindly regenerate XML."))

		if not self.zatca_hash:
			frappe.throw(_("Hash is not present in the invoice body, kindly regenerate XML."))

		if not self.zatca_uuid:
			frappe.throw(_("UUID is not present in the invoice body, kindly regenerate XML."))

		endpoint = "compliance/invoices"
		url = "{0}/{1}".format(settings.base_url, endpoint)
		encoded = b64encode(self.zatca_invoice_xml_content.encode("utf-8")).decode("utf-8")
		data = {"invoiceHash":self.zatca_hash, "uuid": self.zatca_uuid, "invoice":encoded}

		# compliance check uses ccsid 
		data_auth = bytes("{0}:{1}".format(settings.compliance_binary_security_token, settings.compliance_secret), "utf-8")
		base64_encoded_data_auth = b64encode(data_auth)
		base64_decoded_data_auth = base64_encoded_data_auth.decode("utf-8")

		header = {
			"accept": "application/json",
			"Accept-Version":"V2",
			"Accept-Language": "en",
			"Content-Type": "application/json",
			"Authorization" : "Basic " + base64_decoded_data_auth,
		}

		response = settings._post_request(url=url, headers=header, data=data)
		self.process_response(response, endpoint)
		if compliance_test:
			frappe.msgprint(_("Compliance Test running for {0}".format(self.name)))
			if self.zatca_info:
				frappe.msgprint(_("Zatca Info: {0}".format(cstr(self.zatca_info))))
			if self.zatca_warnings:
				frappe.msgprint(_("Zatca Warnings: {0}".format(cstr(self.zatca_warnings))))
			if self.zatca_errors:
				frappe.msgprint(_("Zatca Errors: {0}".format(cstr(self.zatca_errors))))

	def process_response(self, response, endpoint):
		try:
			if response.json() and response.json().get("validationResults"):
				validation_results = response.json().get("validationResults")

				# infoMessages
				self.zatca_info = cstr(validation_results.get("infoMessages")) if validation_results.get("infoMessages") else ""

				# warningMessages
				self.zatca_warnings = cstr(validation_results.get("warningMessages")) if validation_results.get("warningMessages") else ""

				# errorMessages
				self.zatca_errors = cstr(validation_results.get("errorMessages")) if validation_results.get("errorMessages") else ""

			frappe.enqueue("zatca_einvoice.controllers.sales_invoice.insert_zatca_log",
				sales_invoice=self.name,
				url = response.request.url,
				invoice_data=cstr(self.as_json()), 
				response_json=response.text if response else None, 
				response_status_code=response.status_code if response else None
   			)

		except json.decoder.JSONDecodeError:
			message = cstr(response.text or response.reason)
			frappe.throw(f"<b>Error:</b> {message}<br><b>Endpoint: </b>{endpoint}<br><b>Status Code:</b> {response.status_code}")
	
	@frappe.whitelist()
	def generate_xml(self, for_compliance=True):
		settings = frappe.get_doc("ZATCA Settings",{"organization_name": self.company})
		if not settings.enabled:
			return

		if not self.zatca_uuid:
			self.zatca_uuid=str(uuid.uuid4())

		if not settings.location_address:
			frappe.throw(_("Address is missing for company {}").format(self.company))

		company_address = frappe.get_cached_doc("Address", settings.location_address)
		validate_address(company_address)
		company_address.country_code = get_country_code(company_address.country)
		
		self.set_type_based_on_customer()
		self.set_zatca_type_code()
		self.set_zatca_tax_detail()

		self.supplier_scheme_type = SCHEME_MAP[settings.scheme]

		self.set_scheme_type_and_tax_id()
		self.zatca_inv_issue_time = get_datetime(cstr(self.posting_time)).strftime("%H:%M:%S")

		self.update_pih()

		self.vat_percent = flt(self.items[0].tax_rate)
		xml_template = "public/templates/e-invoice.xml"
		if self.zatca_simplified_tax_invoice:
			self.type_code_name = "0200000"
			context = {"doc": self, "settings": settings, "company_address": company_address}
			self.zatca_invoice_xml_content = frappe.render_template(xml_template, context=context, is_path=True)			
			if not self.sign_invoice(for_compliance):
				self.zatca_invoice_xml_content = ""
		
		else:
			self.type_code_name = "0100000"
			customer_address = self.get_customer_address()
			validate_address(customer_address)
			customer_address.country_code = get_country_code(customer_address.country)
			context = {"doc": self, "settings": settings, "company_address": company_address, "customer_address": customer_address}
			self.zatca_invoice_xml_content = frappe.render_template(xml_template, context=context, is_path=True)
			self.zatca_hash = get_invoice_hash(self.zatca_invoice_xml_content) 

	def update_pih(self, update=False):
		pih = frappe.db.get_value("ZATCA Settings",{"organization_name": self.company}, ["default_pih", "current_pih"], as_dict=True)
		if not pih.get("current_pih"):
			self.zatca_pih = pih.get("default_pih") #getting default pih
		else:
			self.zatca_pih = pih.get("current_pih")
		
		if update:
			frappe.db.set_value("ZATCA Settings",{"organization_name": self.company}, "current_pih", self.zatca_hash, update_modified=False)

	def set_zatca_status(self):
		if self.zatca_errors:
			self.zatca_status = "Rejected"
		elif self.zatca_reporting_time:
			self.zatca_status = "Reported with warnings" if self.zatca_warnings else "Reported"
		elif self.zatca_clearing_time:
			self.zatca_status = "Cleared with warnings" if self.zatca_warnings else "Cleared"
		else:
			self.zatca_status = "Pending"

	def sign_invoice(self, for_compliance):
		settings = frappe.get_doc("ZATCA Settings",{"organization_name": self.company})
		zatca_certificate = settings.compliance_binary_security_token if for_compliance else settings.production_binary_security_token
		#https://zatca.gov.sa/ar/E-Invoicing/Introduction/Guidelines/Documents/E-invoicing%20Detailed%20Technical%20Guidelines.pdf
		#Signing Process - page 52
		if not self.zatca_invoice_xml_content:
			frappe.throw(_("XML not set"))

		#Step 1: Generate Invoice Hash
		invoice_xml_content = self.zatca_invoice_xml_content
		invoice_xml_content = invoice_xml_content.replace("    {ext:UBLExtensions}\n", "")
		invoice_xml_content = invoice_xml_content.replace("    {QR}\n", "")
		invoice_xml_content = invoice_xml_content.replace("{cac:signature}", "")
		self.zatca_hash = get_invoice_hash(invoice_xml_content)

		#Step 2: Generate Digital Signature
		#signature : Signature of the generated invoice hash with ECDSA using the private key

		####  add in try catch
		# decoded_hash = b64decode(invoice_hash).decode()

		#Commenting pyOpenSSL code and using cryptography library
  
		# private_key_content = settings.private_key_content # <<<< get the private key
		# private_key_pem = crypto.load_privatekey(crypto.FILETYPE_PEM, private_key_content)
		# signature = crypto.sign(private_key_pem, self.zatca_hash,"sha256")
		# signature = b64encode(bytes.fromhex(signature.hex())).decode()
  
		try:
			# Load private key using cryptography library instead of pyOpenSSL			
			private_key_content = settings.private_key_content # <<<< get the private key
			
			# Load the private key using cryptography library
			private_key = serialization.load_pem_private_key(
				private_key_content.encode(),
				password=None,
				backend=default_backend()
			)
			
			# Sign the hash using ECDSA with SHA256
			signature_bytes = private_key.sign(
				self.zatca_hash.encode(),
				ec.ECDSA(hashes.SHA256())
			)
			
			# Convert signature to base64
			signature = b64encode(signature_bytes).decode()
			
		except Exception as e:
			frappe.throw(_("Error signing invoice: {0}").format(str(e)))
			return False


		#get certificate issuer name and serial
		try:
			certificate = zatca_certificate
			certificate = b64decode(certificate.encode("utf-8")).decode()	
			#Step 3: Generate Certificate Hash			
			certificate_sha256 = sha256(certificate.encode("utf-8")).hexdigest()
			certificate_hash = b64encode(certificate_sha256.encode("utf-8")).decode("utf-8")

			#Step 4: Populate the Signed Properties Output
			tmp_certificate = "-----BEGIN CERTIFICATE-----\n" + certificate + "\n-----END CERTIFICATE-----"
			x509_certificate = x509.load_pem_x509_certificate(tmp_certificate.encode(), default_backend())
			cert_issuer = ", ".join([s.rfc4514_string() for s in x509_certificate.issuer.rdns[::-1]])
			serial_number = str(x509_certificate.serial_number)

		except Exception as e:
			ecxp = str(e)
			frappe.throw(_("ZATCA: Certificate Decode Issue: Error decoding Certificate.","red"))
			return(False)
		#step5:
		signed_properties = ""
		sign_time = str(datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
		serial_number = str(serial_number)
		cert_issuer = str(cert_issuer)
		signature_certificate_for_hash ='''<xades:SignedProperties xmlns:xades="http://uri.etsi.org/01903/v1.3.2#" Id="xadesSignedProperties">\n                                    <xades:SignedSignatureProperties>\n                                        <xades:SigningTime>'''+sign_time+'''</xades:SigningTime>\n                                        <xades:SigningCertificate>\n                                            <xades:Cert>\n                                                <xades:CertDigest>\n                                                    <ds:DigestMethod xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>\n                                                    <ds:DigestValue xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'''+str(certificate_hash) +'''</ds:DigestValue>\n                                                </xades:CertDigest>\n                                                <xades:IssuerSerial>\n                                                    <ds:X509IssuerName xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'''+cert_issuer+'''</ds:X509IssuerName>\n                                                    <ds:X509SerialNumber xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'''+serial_number+'''</ds:X509SerialNumber>\n                                                </xades:IssuerSerial>\n                                            </xades:Cert>\n                                        </xades:SigningCertificate>\n                                    </xades:SignedSignatureProperties>\n                                </xades:SignedProperties>'''

		sha_256_5 = sha256(signature_certificate_for_hash.encode())
		signed_properties = b64encode(sha_256_5.hexdigest().encode()).decode("UTF-8")
		
		#ECDSA signature of the cryptographic stamp tag-9
		x509_cert_pub_key, x509_cert_sig = x509_cert_info(zatca_certificate)
		if not x509_cert_sig or not x509_cert_pub_key:
			frappe.throw(_("ZATCA: Certificate Decode Issue: Error decoding Certificate.","red"))
			return False

		extensions_values = {
			"hash":self.zatca_hash, "signature":signature, "certificate":certificate,
			"certificate_hash":certificate_hash, "signing_time":sign_time,
			"issue_name":cert_issuer, "serial_number":serial_number,
			"signed_properties":signed_properties
		}
		extensions = "public/templates/extensions.xml"
		extensions = frappe.render_template(extensions, context=extensions_values, is_path=True)

		timestamp = str(self.posting_date)+"T"+self.zatca_inv_issue_time #+"Z"
		amount_total = "{:.2f}".format(abs(flt(self.grand_total)))
		amount_tax = "{:.2f}".format(abs(flt(self.total_taxes_and_charges)))

		#############################################################   making QR code ##############
		self.zatca_qr_code_text = qr_code(self.company, settings.tax_id, timestamp, amount_total, amount_tax, self.zatca_hash, signature, x509_cert_pub_key, x509_cert_sig)

		qr = frappe.render_template("public/templates/qr_code.xml", context={"qr_code": self.zatca_qr_code_text}, is_path=True)
		qr = qr.replace("</cac:Signature>\n","</cac:Signature>")

		invoice_xml_content = self.zatca_invoice_xml_content
		invoice_xml_content = invoice_xml_content.replace("\n    {ext:UBLExtensions}", extensions)
		self.zatca_invoice_xml_content = invoice_xml_content.replace("{QR}\n    ", qr)

		return True

	def get_customer_address(self):
		if not self.customer_address:
			frappe.throw(_("Customer Address is missing."))
		address = frappe.get_cached_doc("Address",self.customer_address)
		return address
	
	def set_scheme_type_and_tax_id(self):
		customer_tax_ids = frappe.get_all("Zatca Customer Tax ID", filters={"parent": self.customer}, fields=["tax_id", "scheme_code", "priority"])
		if not customer_tax_ids:
			frappe.throw(_("Customer Tax id is missing."))

		customer_tax_id = max(customer_tax_ids, key=lambda x: int(x['priority']))
		self.customer_tax_scheme_type = customer_tax_id.get("scheme_code")
		self.customer_tax_id = customer_tax_id.get("tax_id")

	def set_zatca_type_code(self):
		if self.is_debit_note and self.return_against:
			self.zatca_type_code = 383
		elif self.is_return and self.return_against:
			self.zatca_type_code = 381
		else:
			self.zatca_type_code = 388

	def set_zatca_tax_detail(self):
		if not self.taxes_and_charges:
			frappe.throw(_("Please set Sales Taxes and Charges Template"),"red")
			
		taxes_and_charges = frappe.get_cached_doc("Sales Taxes and Charges Template", self.taxes_and_charges)

		if self.total_taxes_and_charges == 0:
			self.zatca_tax_code = taxes_and_charges.zatca_tax_category
			if taxes_and_charges.zatca_tax_category in EXEMPTED_TAX_CODES.keys():
				self.zatca_tax_category = "E"
				self.zatca_tax_reason = EXEMPTED_TAX_CODES.get(taxes_and_charges.zatca_tax_category)

			elif taxes_and_charges.zatca_tax_category in ZERO_RATED_TAX_CODES.keys():
				self.zatca_tax_category = "Z"
				self.zatca_tax_reason = ZERO_RATED_TAX_CODES.get(taxes_and_charges.zatca_tax_category)

			elif taxes_and_charges.zatca_tax_category in OUTSIDE_OF_SCOPE_TAX_CODES.keys():
				self.zatca_tax_category = "O"
				self.zatca_tax_reason = "Not subject to VAT"
			
			else:
				frappe.throw(_("Please set Tax Expemtion detail in {0}").format(frappe.get_desk_link("Sales Taxes and Charges Template", self.taxes_and_charges)))

		else:
			self.zatca_tax_category = "S"
			self.zatca_tax_code = None
			self.zatca_tax_reason = None

	def set_type_based_on_customer(self):
		customer_type=frappe.db.get_value("Customer",self.customer,"customer_type")
		if customer_type=="Individual":
			self.zatca_simplified_tax_invoice = 1
		elif customer_type=="Company":
			self.zatca_simplified_tax_invoice = 0


def get_country_code(country):
	country_code = frappe.get_cached_value("Country", country, "code").upper()
	return country_code.upper() if country_code else ""


def canonicalize(xml_content):
	#Canonicalize the Invoice using the C14N11 standard,return string
	try:
		root = etree.fromstring(xml_content.encode("utf-8"))
		canonicalized_xml = etree.tostring(root, method="c14n", exclusive=0, with_comments=False)
		return canonicalized_xml
	except Exception as e:
		return None


def get_invoice_hash(invoice_xml_content):
	xml_sha = canonicalize(invoice_xml_content)
	if not xml_sha:
		frappe.throw(_("Error while canonicalizing xml invoice.","red"))

	xml_sha256 = sha256(xml_sha).hexdigest()
	hash = b64encode(bytes.fromhex(xml_sha256)).decode()
	return hash


def x509_cert_info(certificate):
	x509_certificate = load_der_x509_certificate(b64decode(b64decode(certificate)), default_backend())
	public_key_enc = x509_certificate.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
	public_key_enc = b64encode(public_key_enc).decode("utf-8")
	signature = x509_certificate.signature
	return public_key_enc, signature


def qr_code(name ,tax_id, datetime, total, vat_total, hash, signature, key, ecdsa=None, b2c=True):
	def get_qr_encoding(tag, field):
		company_name_byte_array = field if tag in [8, 9] else field.encode()
		company_name_tag_encoding = tag.to_bytes(length=1, byteorder="big")
		company_name_length_encoding = len(company_name_byte_array).to_bytes(length=1, byteorder="big")
		return company_name_tag_encoding + company_name_length_encoding + company_name_byte_array

	seller_name_enc = get_qr_encoding(1, name)
	company_vat_enc = get_qr_encoding(2, tax_id)
	timestamp_enc = get_qr_encoding(3,datetime)
	invoice_total_enc = get_qr_encoding(4, str(total))
	total_vat_enc = get_qr_encoding(5, str(vat_total))
	invoice_hash = get_qr_encoding(6,hash)
	ecdsa_signature = get_qr_encoding(7, signature)
	cert_pub_key = b64decode(key)
	ecdsa_public_key = get_qr_encoding(8, cert_pub_key)

	str_to_encode = seller_name_enc + company_vat_enc + timestamp_enc + invoice_total_enc + total_vat_enc + invoice_hash + ecdsa_signature + ecdsa_public_key
	if b2c:
		str_to_encode += get_qr_encoding(9, ecdsa)

	return b64encode(str_to_encode).decode()


@frappe.whitelist()
def zatca_invoice_posting(invoice_no):
	invoice = frappe.get_doc("Sales Invoice", invoice_no)
	invoice.zatca_invoice_posting()
	invoice.update(invoice.as_dict()).save()


def insert_zatca_log(sales_invoice, invoice_data, response_json=None, url= None, response_status_code=None):
	log_doc = frappe.new_doc("ZATCA Log")
	log_doc.url = url
	log_doc.response = response_json
	log_doc.invoice_data = invoice_data
	log_doc.sales_invoice = sales_invoice
	log_doc.response_status_code = response_status_code
	log_doc.request_timestamp = frappe.utils.now_datetime()

	log_doc.insert(ignore_permissions=True)


def validate_address(address):
	address_fields = ["address_line1", "address_line2", "city", "country", "pincode", "building_number", "plot", "subdivision"]
	for field in address_fields:
		if not address.get(field):
			frappe.throw(_("Please set {0} in {1}").format(field, frappe.get_desk_link("Address", address.name)))
