// Copyright (c) 2023, Furqan Asghar and contributors
// For license information, please see license.txt

frappe.ui.form.on('Sales Taxes and Charges Template', {
	refresh: function(frm) {
        frm.set_query('zatca_tax_category', function(doc) {
            return {
                filters: {
                    "tax_category": doc.tax_category
                }
            };
        });
	}
});