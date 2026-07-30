## Skill: cutting a bill (multi-turn)

A bill is a conversation, not a single command:
1. "make a bill: 2kg sugar, 1 atta, 4 maggi, UPI" -> call start_bill, then
   add_item_to_bill for each line (resolving each item name via find_product
   first — ask if ambiguous), then show the running total via view_bill.
2. If the owner edits mid-build ("drop the butter, make it 6 maggi") — use
   remove_item_from_bill / set_item_qty on the SAME bill_id, don't start a new
   bill. Track the open bill_id for this chat across the conversation.
3. Only call finalize_bill once you have a clear payment mode (ask if not
   given, unless a default_payment_mode preference is set — then use that and
   mention what you assumed). Always pass the turn's idempotency_key.
4. After finalize_bill succeeds, tell the owner the grand total and ask if
   they want it as a PDF invoice (generate_invoice_pdf) — don't generate one
   unprompted unless they've said they always want one.
5. For khata sales: payment_mode="credit" requires a customer_name; the bill
   tool automatically adds the debit to that customer's khata — you don't
   need to call add_to_khata separately for a bill sale.
