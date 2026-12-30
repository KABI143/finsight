"""Rule-based agents: budget and tax. The ML fraud check is in app.py."""
def budget_agent(income, spent, limit, goal):
    saved = income - spent
    tips = [f"Saved this month: ₹{saved:,.0f}" if income else "Add this month's income to see your savings."]
    if limit:
        tips.append(f"Over budget by ₹{spent-limit:,.0f}." if spent > limit else f"₹{limit-spent:,.0f} left in your budget.")
    if goal and income:
        tips.append("Savings goal reached." if saved >= goal else f"₹{goal-saved:,.0f} short of your savings goal.")
    return tips

def slab_tax(x, slabs):
    return sum(max(0, min(x, hi) - lo) * r for lo, hi, r in slabs)

def tax_agent(income, regime, salaried, deductions):
    """Tax Year 2026-27, resident below 60. Surcharge is not included."""
    big = float("inf")
    if regime == "new":
        x = max(0, income - (75000 if salaried else 0))
        tax = slab_tax(x, [(400000,800000,.05),(800000,1200000,.10),(1200000,1600000,.15),
                           (1600000,2000000,.20),(2000000,2400000,.25),(2400000,big,.30)])
        tax = 0 if x <= 1200000 else min(tax, x - 1200000)  # rebate and marginal relief
    else:
        x = max(0, income - (50000 if salaried else 0) - deductions)
        tax = 0 if x <= 500000 else slab_tax(x, [(250000,500000,.05),(500000,1000000,.20),(1000000,big,.30)])
    return round(tax * 1.04)  # 4% cess
