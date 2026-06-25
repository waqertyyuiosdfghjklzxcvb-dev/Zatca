// Copyright (c) 2023, Furqan Asghar and contributors
// For license information, please see license.txt

frappe.ui.form.on('ZATCA Settings', {
	setup: function (frm) {
		frm.set_query("customer", () => {
			return {
				filters: {
					customer_type: "Individual"
				},
			};
		});

		frm.set_query("customer_co", () => {
			return {
				filters: {
					customer_type: "Company"
				},
			};
		});

		frm.set_query("income_account", () => {
			return {
				filters: {
					company: frm.doc.company,
					root_type: "Income",
					is_group: 0,
				},
			};
		});

		frm.set_query("debit_to", function (doc) {
			return {
				filters: {
					account_type: "Receivable",
					is_group: 0,
					company: doc.company,
				},
			};
		});

		frm.set_query("taxes_and_charges", function () {
			return {
				filters: { company: frm.doc.company },
			};
		});
	},
	refresh: function(frm) {
		if (!frm.is_new()) {
			frm.events.zatca_onbaord(frm);
		}

		frm.set_query('location_address', function(doc) {
			return {
				filters: {
					'link_doctype': 'Company',
					'link_name': frm.doc.organization_name
				}
			}
		})
	},
	zatca_onbaord: function(frm) {

		var fields = [
			{
				fieldtype: "Data",
				label: __("OTP"),
				fieldname: "otp",
				default: "123345",
				reqd: 1,
			},
		]
		if (!frm.doc.enabled){
			frm.add_custom_button(__('Onboard'), function(){
				let d = new frappe.ui.Dialog({
					title: 'Get compliance CSID',
					fields: fields,
					size: 'small', // small, large, extra-large 
					primary_action_label: 'Request',
					primary_action(values) {
						let args = {
							otp: values.otp
						}
						frappe.call({
							method: "generate_production_csid",
							doc: frm.doc,
							args: args,
							callback: function (r) {
								frm.refresh();
								d.hide();
								frappe.msgprint(__("Configuration Generated..."));
							},
						});
						
						d.hide();
					}
				});
				
				d.show();
			},__("Zatca Integration Actions"));
		}

		if (frm.doc.enabled){
			frm.add_custom_button(__('Renew production CSID'), function(){
				frappe.prompt(
					{
						fieldtype: "Data",
						label: __("OTP"),
						fieldname: "otp",
						default: "123456",
						reqd: 1,
					},
					function (data) {
						frappe.call({
							method: "renew_production_csid",
							doc: frm.doc,
							args: {
								otp: data.otp,
							},
							callback: function (r) {
								frm.refresh();
								frappe.msgprint(__("Configuration Renewed..."));
							},
						});
					},
					__("Renew production CSID"),
					__("Request")
				);

			},__("Zatca Integration Actions"));


			frm.add_custom_button(__('Reset'), function(){
				frappe.call({
					method: "zatca_reset",
					doc: frm.doc,
					callback: function (r) {
						frm.refresh();
						frappe.msgprint(__("Reset Successfull please configure again..."));
					},
				});

			},__("Zatca Integration Actions"));
		}
	},

	location_address: function(frm){
		if(frm.doc.location_address){
			frappe.call({
				method: 'frappe.contacts.doctype.address.address.get_address_display',
				args: {
					"address_dict": frm.doc.location_address
				},
				callback: function(r) {
					frm.set_value("address_display", r.message);
				}
			});
		}
		if(!frm.doc.location_address){
			frm.set_value("address_display", "");
		}
	},
});
