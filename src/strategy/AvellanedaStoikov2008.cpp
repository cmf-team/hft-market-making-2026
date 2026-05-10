#include "strategy/AvellanedaStoikov2008.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>

namespace cmf {

std::vector<Action> AvellanedaStoikov2008::onEvent(const MarketEvent& event) {
    const auto* book = std::get_if<BookSnap>(&event);
    if (!book) return {};

    mid_history_.push_back(book->mid());
    if (mid_history_.size() > params_.sigma_window)
        mid_history_.pop_front();

    if (book->timestamp - last_requote_ns_ < params_.requote_interval_ns)
        return {};

    last_requote_ns_ = book->timestamp;
    return buildQuotes(*book, book->timestamp);
}

void AvellanedaStoikov2008::onFill(const Fill& fill) {
    double sign = (fill.side == Side::Buy) ? 1.0 : -1.0;
    inventory_ += sign * fill.size;
}

std::pair<Price, Price> AvellanedaStoikov2008::computeQuotes(const BookSnap& book) {
    double s = book.mid();
    double sig2T = sigma() * sigma() * params_.horizon_seconds;
    double reserve = s - inventory_ * params_.gamma * sig2T;
    double half_spread =
        params_.gamma * sig2T * 0.5 + (1.0 / params_.gamma) * std::log(1.0 + params_.gamma / params_.k);

    return {roundToTick(reserve - half_spread), roundToTick(reserve + half_spread)};
}

std::vector<Action> AvellanedaStoikov2008::buildQuotes(const BookSnap& book, NanoTime /*ts*/) {
    if (mid_history_.size() < 2) return {};

    auto [bid_px, ask_px] = computeQuotes(book);

    std::vector<Action> actions;
    actions.push_back(CancelAll{});

    Quantity bid_sz = params_.quote_size;
    Quantity ask_sz = params_.quote_size;
    if (inventory_ >= params_.inventory_clip) bid_sz = 0.0;
    if (inventory_ <= -params_.inventory_clip) ask_sz = 0.0;

    if (bid_sz > 0.0 && bid_px > 0.0)
        actions.push_back(PlaceOrder{Side::Buy, bid_px, bid_sz});
    if (ask_sz > 0.0 && ask_px > bid_px)
        actions.push_back(PlaceOrder{Side::Sell, ask_px, ask_sz});

    return actions;
}

double AvellanedaStoikov2008::sigma() const noexcept {
    if (mid_history_.size() < 2) return 0.0;

    std::vector<double> ret;
    ret.reserve(mid_history_.size() - 1);
    for (std::size_t i = 1; i < mid_history_.size(); ++i) {
        if (mid_history_[i - 1] > 1e-12)
            ret.push_back(std::log(mid_history_[i] / mid_history_[i - 1]));
    }
    if (ret.empty()) return 0.0;

    double mean = std::accumulate(ret.begin(), ret.end(), 0.0) / static_cast<double>(ret.size());
    double var = 0.0;
    for (double r : ret) {
        double d = r - mean;
        var += d * d;
    }
    return std::sqrt(var / static_cast<double>(ret.size()));
}

Price AvellanedaStoikov2008::roundToTick(Price price) const noexcept {
    return std::round(price / params_.tick_size) * params_.tick_size;
}

} // namespace cmf
