#pragma once
#include <vector>
#include <cstdint>
#include <cmath>
#include <string>
#include "orderbook.hpp"
#include "strategy.hpp"

namespace mm {

struct MarketData {
    std::vector<int64_t> ts;
    std::vector<double>  bid, ask, bid_size, ask_size, max_buy_trade, min_sell_trade;
    [[nodiscard]] inline size_t size() const noexcept { return ts.size(); }
};

struct StepLog { int64_t ts; double mid, inventory, cash, pnl, turnover, quoted_bid, quoted_ask; };

struct Summary {
    std::string name, exec_model;
    double final_pnl, max_abs_inventory, final_inventory, turnover;
    uint64_t n_trades;
};

class Backtester {
public:
    Backtester(const MarketData& d, AvellanedaStoikov& strat, ExecModel em = ExecModel::Crossing) noexcept
        : data_(d), strat_(strat), book_(em), exec_model_(em) {}

    std::vector<StepLog> run(bool keep_history = true) {
        const size_t N = data_.size();
        std::vector<StepLog> hist;
        if (keep_history) hist.reserve(N);

        const double T = strat_.params().T;
        const double inv_total = 1.0 / static_cast<double>(N);
        const double order_size = strat_.params().order_size;

        for (size_t i = 0; i < N; ++i) {
            const double t = static_cast<double>(i) * inv_total * T;
            book_.update_market(data_.bid[i], data_.ask[i],
                std::isnan(data_.max_buy_trade[i]) ? std::nullopt : std::optional<double>{data_.max_buy_trade[i]},
                std::isnan(data_.min_sell_trade[i]) ? std::nullopt : std::optional<double>{data_.min_sell_trade[i]});

            for (const auto& o : book_.match()) { strat_.on_fill(o.side, o.fill_price, o.size, data_.ts[i]); turnover_ += o.fill_price * o.size; }
            book_.cancel_all();

            const auto [bp, ap] = strat_.quote(data_.bid[i], data_.ask[i], t, data_.bid_size[i], data_.ask_size[i]);
            if (bp < ap) { book_.place_bid(bp, order_size); book_.place_ask(ap, order_size); }

            const double mid = book_.mid();
            if (keep_history) hist.push_back({data_.ts[i], mid, strat_.inventory(), strat_.cash(), strat_.mtm_pnl(mid), turnover_, bp, ap});
        }
        return hist;
    }

    [[nodiscard]] Summary summarize(const std::vector<StepLog>& hist, const std::string& name) const {
        Summary s{name, (exec_model_ == ExecModel::Crossing) ? "crossing" : "trade_based", hist.empty() ? 0.0 : hist.back().pnl, 0.0, strat_.inventory(), turnover_, strat_.trades().size()};
        for (const auto& r : hist) s.max_abs_inventory = std::max(s.max_abs_inventory, std::abs(r.inventory));
        return s;
    }
private:
    const MarketData& data_; AvellanedaStoikov& strat_; OrderBook book_; ExecModel exec_model_; double turnover_ = 0.0;
};

} // namespace mmrrr