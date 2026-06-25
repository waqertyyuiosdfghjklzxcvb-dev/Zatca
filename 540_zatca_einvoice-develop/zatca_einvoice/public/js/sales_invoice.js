frappe.ui.form.on('Sales Invoice', {
	refresh(frm) {
		frappe.db.get_value("ZATCA Settings", {"organization_name": frm.doc.company} , "zatca_invoice_posting_mechanism", (r) => {
			if (cur_frm.doc.docstatus === 1 && (r.zatca_invoice_posting_mechanism === "Manual" || ["Pending", "Rejected", "Overdue"].includes(cur_frm.doc.zatca_status))) {
				frm.add_custom_button(__("Zatca Invoice Post"), function() {
					frappe.call({
						method:"zatca_einvoice.controllers.sales_invoice.zatca_invoice_posting",
						args: {
							"invoice_no": frm.doc.name
						},		
						freeze: true,				
						callback(r){
							if(!r.exc){
								frm.reload_doc();
							}
						}
					})
				})
			}
		});
	},
})
