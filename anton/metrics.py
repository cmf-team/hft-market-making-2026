def compute_pnl(cash, inventory, mid_price):
    """Mark to market equity at given mid."""
    return cash + inventory * mid_price


def max_drawdown(equity_curve):
    if not equity_curve:
        return 0.0
    # running peak then max drop from that peak one pass
    peak = equity_curve[0]
    mdd = 0.0
    for x in equity_curve:
        peak = max(peak, x)
        mdd = max(mdd, peak - x)
    return mdd


def summarize_run(run_result):
    # final_mid comes from engine last row in that run for consistent MTM
    pnl = compute_pnl(run_result["cash"], run_result["inventory"], run_result["final_mid"])
    eq = run_result["equity_curve"]
    avg_eq = sum(eq) / len(eq) if eq else 0.0
    return {
        "pnl": pnl,
        "inventory": run_result["inventory"],
        "turnover": run_result["turnover"],
        "fills": run_result["fills"],
        "max_drawdown": max_drawdown(eq),
        "avg_equity": avg_eq,
    }
