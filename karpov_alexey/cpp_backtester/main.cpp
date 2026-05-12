#include <iostream>
#include <iomanip>
#include <string>
#include <chrono>
#include <numeric>
#include "src/data_loader.hpp"
#include "src/microprice.hpp"
#include "src/backtester.hpp"

using namespace mm;

static ASParams calibrate_params(const MarketData& md) {
    ASParams p;
    p.gamma = 0.1; p.T = 1.0; p.order_size = 1.0;
    if (md.size() < 2) return p;

    double var = 0.0;
    std::vector<double> spreads;
    spreads.reserve(md.size());
    double prev_mid = 0.5 * (md.bid[0] + md.ask[0]);

    for (size_t i = 1; i < md.size(); ++i) {
        double mid = 0.5 * (md.bid[i] + md.ask[i]);
        double diff = mid - prev_mid;
        var += diff * diff;
        prev_mid = mid;
        spreads.push_back(md.ask[i] - md.bid[i]);
    }
    p.sigma = std::sqrt(var / md.size());

    std::nth_element(spreads.begin(), spreads.begin() + spreads.size()/2, spreads.end());
    double med = spreads[spreads.size()/2];
    p.k = (med > 0.0) ? 1.0 / med : 1000.0;
    return p;
}

int main(int argc, char** argv) {
    const std::string lob_path = (argc > 1) ? argv[1] : "data/lob.csv";
    const std::string trades_path = (argc > 2) ? argv[2] : "data/trades.csv";

    std::cout << "Loading data...\n";
    MarketData md = load_lob(lob_path, 5);
    auto trades = load_trades(trades_path);
    align_trades_to_lob(md, trades);
    trades.clear();
    trades.shrink_to_fit();

    std::cout << "Loaded " << md.size() << " LOB rows.\n";

    size_t with_buy = 0, with_sell = 0;
    for (size_t i = 0; i < md.size(); ++i) {
        if (!std::isnan(md.max_buy_trade[i])) ++with_buy;
        if (!std::isnan(md.min_sell_trade[i])) ++with_sell;
    }
    std::cout << "Trades aligned -> Buy matches: " << with_buy << " | Sell matches: " << with_sell << "\n";

    if (md.size() == 0) {
        std::cout << "ERROR: DATA IS EMPTY!\n";
        return 1;
    }

    std::cout << "Calibrating Microprice Markov Chain...\n";
    std::vector<double> G_star = MicropriceEstimator::calibrate(md);

    ASParams base = calibrate_params(md);
    base.microprice_G = G_star;

    struct Experiment { std::string name; bool use_microprice; ExecModel exec_model; };
    std::vector<Experiment> experiments = {
        {"AS_2008_crossing", false, ExecModel::Crossing},
        {"AS_2018_crossing", true,  ExecModel::Crossing},
        {"AS_2008_trade",    false, ExecModel::TradeBased},
        {"AS_2018_trade",    true,  ExecModel::TradeBased},
    };

    std::cout << "\n" << std::left << std::setw(20) << "name" << std::setw(15) << "exec_model" << "final_pnl\n";
    std::cout << std::string(45, '-') << "\n";
    for (const auto& exp : experiments) {
        ASParams p = base;
        p.use_microprice = exp.use_microprice;
        AvellanedaStoikov strat(p);
        Backtester bt(md, strat, exp.exec_model);
        auto hist = bt.run(true);
        auto s = bt.summarize(hist, exp.name);
        std::cout << std::left << std::setw(20) << s.name << std::setw(15) << s.exec_model << s.final_pnl << "\n";
    }
    return 0;
}