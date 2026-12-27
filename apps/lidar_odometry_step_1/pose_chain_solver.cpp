#include "pose_chain_solver.h"

#include <algorithm>

void PoseChainSolver::reset(size_t num_poses)
{
    diagonal_.assign(num_poses, Block::Zero());
    below_diagonal_.assign(num_poses > 0 ? num_poses - 1 : 0, Block::Zero());
    rhs_.setZero(static_cast<Eigen::Index>(num_poses * 6));
}

void PoseChainSolver::assemble()
{
    column_starts_.assign(1, 0);
    rows_.clear();
    values_.clear();

    for (size_t pose = 0; pose < diagonal_.size(); ++pose)
    {
        const int first = static_cast<int>(pose * 6);
        for (int col = 0; col < 6; ++col)
        {
            for (int row = col; row < 6; ++row)
            {
                const double value = diagonal_[pose](row, col);
                if (row == col || value != 0.0)
                {
                    rows_.push_back(first + row);
                    values_.push_back(value);
                }
            }

            if (pose + 1 < diagonal_.size())
            {
                for (int row = 0; row < 6; ++row)
                {
                    const double value = below_diagonal_[pose](row, col);
                    if (value != 0.0)
                    {
                        rows_.push_back(first + 6 + row);
                        values_.push_back(value);
                    }
                }
            }
            column_starts_.push_back(static_cast<int>(rows_.size()));
        }
    }
}

const Eigen::VectorXd& PoseChainSolver::solve()
{
    assemble();

    if (column_starts_ == analyzed_column_starts_ && rows_ == analyzed_rows_)
    {
        std::copy(values_.begin(), values_.end(), matrix_.valuePtr());
    }
    else
    {
        const Eigen::Index size = rhs_.size();
        matrix_ = Eigen::Map<const Eigen::SparseMatrix<double>>(
            size, size, static_cast<Eigen::Index>(values_.size()), column_starts_.data(), rows_.data(), values_.data());
        cholesky_.analyzePattern(matrix_);
        analyzed_column_starts_ = column_starts_;
        analyzed_rows_ = rows_;
    }
    cholesky_.factorize(matrix_);
    solution_ = cholesky_.solve(rhs_);
    return solution_;
}
