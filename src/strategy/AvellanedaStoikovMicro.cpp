#include "strategy/AvellanedaStoikovMicro.hpp"

#include <algorithm>
#include <cmath>

namespace cmf {

std::vector<Action> AvellanedaStoikovMicro::onEvent(const MarketEvent& event) {
    if (const auto* trade = std::get_if<Trade>(&event)) {
        double sign = (trade->side == Side::Buy) ? 1.0 : -1.0;
        ema_flow_ += mp_.flow_alpha * (sign * trade->size - ema_flow_);
    }
    return AvellanedaStoikov2008::onEvent(event);
}

std::pair<Price, Price> AvellanedaStoikovMicro::computeQuotes(const BookSnap& book) {
    double fair = book.microprice(mp_.micro_depth);
    double imbal = book.imbalance(1);
    double sig2T = sigma() * sigma() * params_.horizon_seconds;

    double half_spread =
        params_.gamma * sig2T * 0.5 + (1.0 / params_.gamma) * std::log(1.0 + params_.gamma / params_.k);

    if (std::abs(ema_flow_) > mp_.flow_widen_threshold)
        half_spread *= mp_.flow_widen_factor;

    // skew reserve price toward direction of imbalance
    double reserve = fair - inventory_ * params_.gamma * sig2T + mp_.skew_strength * imbal * half_spread;

    return {roundToTick(reserve - half_spread), roundToTick(reserve + half_spread)};
}

std::vector<Action> AvellanedaStoikovMicro::buildQuotes(const BookSnap& book, NanoTime /*ts*/) {
    if (mid_history_.size() < 2) return {};

    auto [bid_px, ask_px] = computeQuotes(book);

    std::vector<Action> actions;
    actions.push_back(CancelAll{});

    double q_ratio = std::clamp(std::abs(inventory_) / params_.inventory_clip, 0.0, 1.0);
    Quantity bid_sz = params_.quote_size;
    Quantity ask_sz = params_.quote_size;

    // scale down the side that increases existing inventory exposure
    if (inventory_ > 0) bid_sz *= std::max(0.0, 1.0 - mp_.inv_size_skew * q_ratio);
    if (inventory_ < 0) ask_sz *= std::max(0.0, 1.0 - mp_.inv_size_skew * q_ratio);

    if (inventory_ >= params_.inventory_clip) bid_sz = 0.0;
    if (inventory_ <= -params_.inventory_clip) ask_sz = 0.0;

    if (bid_sz > 0.0 && bid_px > 0.0)
        actions.push_back(PlaceOrder{Side::Buy, bid_px, bid_sz});
    if (ask_sz > 0.0 && ask_px > bid_px)
        actions.push_back(PlaceOrder{Side::Sell, ask_px, ask_sz});

    return actions;
}

} // namespace cmf
