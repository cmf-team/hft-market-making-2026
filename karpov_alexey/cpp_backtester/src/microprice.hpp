#pragma once
#include <vector>
#include <cmath>
#include <algorithm>
#include "backtester.hpp"

namespace mm {

class MicropriceEstimator {
public:
    static constexpr int N_IMB = 10;
    static constexpr int M_SPR = 5;
    static constexpr int N_STATES = N_IMB * M_SPR;
    static constexpr double TICK_SIZE = 1e-6;

    static std::vector<double> calibrate(const MarketData& md) {
        std::vector<std::vector<double>> Q(N_STATES, std::vector<double>(N_STATES, 0.0));
        std::vector<double> R_up(N_STATES, 0.0);
        std::vector<double> R_down(N_STATES, 0.0);
        std::vector<double> row_sums(N_STATES, 0.0);

        auto get_state = [](double bid_sz, double ask_sz, double bid, double ask) -> int {
            double tot = bid_sz + ask_sz;
            double imb = (tot > 0) ? (bid_sz / tot) : 0.5;
            int i = std::clamp(static_cast<int>(imb * N_IMB), 0, N_IMB - 1);
            int s = std::clamp(static_cast<int>((ask - bid) / TICK_SIZE) - 1, 0, M_SPR - 1);
            return i * M_SPR + s;
        };

        for (size_t i = 0; i < md.size() - 1; ++i) {
            int u = get_state(md.bid_size[i], md.ask_size[i], md.bid[i], md.ask[i]);
            double mid_t = 0.5 * (md.bid[i] + md.ask[i]);
            double mid_next = 0.5 * (md.bid[i+1] + md.ask[i+1]);
            double dm = mid_next - mid_t;

            if (dm > 1e-8) {
                R_up[u] += 1.0;
            } else if (dm < -1e-8) {
                R_down[u] += 1.0;
            } else {
                int v = get_state(md.bid_size[i+1], md.ask_size[i+1], md.bid[i+1], md.ask[i+1]);
                Q[u][v] += 1.0;
            }
            row_sums[u] += 1.0;
        }

        for (int i = 0; i < N_STATES; ++i) {
            if (row_sums[i] > 0) {
                for (int j = 0; j < N_STATES; ++j) Q[i][j] /= row_sums[i];
                R_up[i] /= row_sums[i];
                R_down[i] /= row_sums[i];
            }
        }

        std::vector<double> G1(N_STATES, 0.0);
        for (int i = 0; i < N_STATES; ++i) {
            G1[i] = R_up[i] * TICK_SIZE - R_down[i] * TICK_SIZE;
        }

        std::vector<std::vector<double>> A(N_STATES, std::vector<double>(N_STATES, 0.0));
        for (int i = 0; i < N_STATES; ++i) {
            for (int j = 0; j < N_STATES; ++j) {
                A[i][j] = (i == j ? 1.0 : 0.0) - Q[i][j];
            }
        }

        return solve_linear_system(A, G1);
    }

private:
    static std::vector<double> solve_linear_system(std::vector<std::vector<double>> A, std::vector<double> b) {
        int n = A.size();
        for (int i = 0; i < n; ++i) {
            double max_el = std::abs(A[i][i]);
            int max_row = i;
            for (int k = i + 1; k < n; ++k) {
                if (std::abs(A[k][i]) > max_el) { max_el = std::abs(A[k][i]); max_row = k; }
            }
            std::swap(A[i], A[max_row]);
            std::swap(b[i], b[max_row]);

            for (int k = i + 1; k < n; ++k) {
                double c = -A[k][i] / A[i][i];
                for (int j = i; j < n; ++j) {
                    if (i == j) A[k][j] = 0;
                    else A[k][j] += c * A[i][j];
                }
                b[k] += c * b[i];
            }
        }
        std::vector<double> x(n, 0.0);
        for (int i = n - 1; i >= 0; --i) {
            x[i] = b[i];
            for (int k = i + 1; k < n; ++k) x[i] -= A[i][k] * x[k];
            x[i] /= A[i][i];
        }
        return x;
    }
};

} // namespace mm