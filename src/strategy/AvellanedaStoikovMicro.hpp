#pragma once

#include "strategy/AvellanedaStoikov2008.hpp"

namespace cmf {

// Extends AS-2008 with:
//   - Microprice as fair value (Stoikov 2018)
//   - Order-book imbalance skew on the reserve price
//   - EMA trade-flow burst detection -> spread widening
//   - Inventory-proportional order sizing
struct ASMicroParams : AS2008Params {
    std::size_t micro_depth = 3;
    double skew_strength = 0.5;          // imbalance sensitivity
    double inv_size_skew = 0.7;          // inventory-based size decay
    double flow_alpha = 0.05;            // EMA smoothing for signed trade flow
    double flow_widen_threshold = 5000.0;
    double flow_widen_factor = 1.5;
};

class AvellanedaStoikovMicro : public AvellanedaStoikov2008 {
public:
    explicit AvellanedaStoikovMicro(ASMicroParams params = {})
        : AvellanedaStoikov2008(params), mp_(params) {}

    std::vector<Action> onEvent(const MarketEvent& event) override;

protected:
    std::pair<Price, Price> computeQuotes(const BookSnap& book) override;
    std::vector<Action> buildQuotes(const BookSnap& book, NanoTime ts) override;

private:
    ASMicroParams mp_;
    double ema_flow_ = 0.0;
};

} // namespace cmf
