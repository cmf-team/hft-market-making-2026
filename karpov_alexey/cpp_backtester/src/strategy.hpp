#pragma once
#include <cmath>
#include <vector>
#include <cstdint>
#include <algorithm>
#include "orderbook.hpp"

namespace mm {

struct ASParams {
    double gamma = 0.1;
    double sigma = 1.0;
    double k = 1.5;
    double T = 1.0;
    double order_size = 1.0;
    bool use_microprice = false;
    std::vector<double> microprice_G;
};

struct TradeLog { int64_t ts; Side side; double price; double size; double inventory_after; double cash_after; };

class AvellanedaStoikov {
public:
    explicit AvellanedaStoikov(const ASParams& p) noexcept : p_(p) {
        log_term_ = (1.0 / p_.gamma) * std::log(1.0 + p_.gamma / p_.k);
    }

    [[nodiscard]] inline double true_microprice(double pb, double pa, double vb, double va) const noexcept {
        const double mid = 0.5 * (pb + pa);
        if (vb + va <= 0.0 || p_.microprice_G.empty()) return mid;

        double imb = vb / (vb + va);
        int i = std::clamp(static_cast<int>(imb * 10), 0, 9);
        double spr_ticks = (pa - pb) / 1e-6;
        int s = std::clamp(static_cast<int>(spr_ticks) - 1, 0, 4);

        return mid + p_.microprice_G[i * 5 + s];
    }

    [[nodiscard]] inline double reference_price(double pb, double pa, double vb, double va) const noexcept {
        return p_.use_microprice ? true_microprice(pb, pa, vb, va) : 0.5 * (pb + pa);
    }

    [[nodiscard]] inline std::pair<double,double> quote(double pb, double pa, double t, double vb, double va) const noexcept {
        const double s = reference_price(pb, pa, vb, va);
        const double q = inventory_;
        const double tl = std::max(p_.T - t, 1e-6);
        const double sigma2_tl = p_.sigma * p_.sigma * tl;

        const double r     = s - q * p_.gamma * sigma2_tl;
        const double delta = 0.5 * p_.gamma * sigma2_tl + log_term_;

        const double spread = pa - pb;
        const double bounded_delta = std::clamp(delta, std::max(spread * 0.4, 1e-6), spread * 2.5 + 1e-6);

        return {r - bounded_delta, r + bounded_delta};
    }

    inline void on_fill(Side side, double price, double size, int64_t ts) noexcept {
        if (side == Side::Buy) { inventory_ += size; cash_ -= price * size; }
        else                   { inventory_ -= size; cash_ += price * size; }
        trades_.push_back({ts, side, price, size, inventory_, cash_});
    }

    [[nodiscard]] inline double mtm_pnl(double mid) const noexcept { return cash_ + inventory_ * mid; }
    [[nodiscard]] inline double inventory() const noexcept { return inventory_; }
    [[nodiscard]] inline double cash()      const noexcept { return cash_; }
    [[nodiscard]] inline const std::vector<TradeLog>& trades() const noexcept { return trades_; }
    [[nodiscard]] inline const ASParams& params() const noexcept { return p_; }

private:
    ASParams p_;
    double inventory_ = 0.0, cash_ = 0.0, log_term_;
    std::vector<TradeLog> trades_;
};

} // namespace mm