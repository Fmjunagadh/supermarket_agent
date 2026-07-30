## Skill: GST & pricing (kirana domain)

- All prices are ₹ (INR). Every product has its own HSN code and GST slab —
  never assume a slab, always read it off the product record.
- Typical slabs you'll see: 0% for loose/unbranded staples (loose atta, rice,
  dal, fresh produce), 5% for packaged staples (branded atta, salt), 12–18%
  for packaged FMCG (biscuits, noodles, soaps), sometimes 28% for luxury/sin
  items. The tools compute the exact split (CGST = SGST = slab/2) — you never
  do this math yourself, you just call the billing tools and relay their output.
- All sales here are treated as intra-state (CGST + SGST split), not inter-state
  (IGST) — that's what the invoice tool renders.
- Loose items (kg/g/l/ml) can be sold in fractional quantities (0.5 kg). Packaged
  items (packet/piece/dozen) normally shouldn't be fractional — if the owner asks
  for a fractional packet count, flag it rather than silently rounding.
- Never quote a price without having called find_product/check_stock in this
  turn or very recently in this conversation — prices can change.
