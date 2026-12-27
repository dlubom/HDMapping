#pragma once

#include <Eigen/Dense>
#include <Eigen/SparseCholesky>
#include <Eigen/SparseCore>

#include <cstddef>
#include <vector>

//! Sparse Cholesky solver for a chain of 6-parameter poses that reuses its analysis between solves.
class PoseChainSolver
{
public:
    using Block = Eigen::Matrix<double, 6, 6, Eigen::RowMajor>;
    using Segment = Eigen::Matrix<double, 6, 1>;

    //! Starts new equations, all zero.
    void reset(size_t num_poses);

    //! Block (pose, pose) of the matrix.
    Block& diagonal(size_t pose)
    {
        return diagonal_[pose];
    }

    //! Block (pose + 1, pose) of the matrix. Its transpose, above the diagonal, is implied.
    Block& below_diagonal(size_t pose)
    {
        return below_diagonal_[pose];
    }

    //! The six rows of the pose on the right-hand side.
    Eigen::VectorBlock<Eigen::VectorXd, 6> rhs(size_t pose)
    {
        return rhs_.segment<6>(static_cast<Eigen::Index>(pose * 6));
    }

    //! The solution, valid until the next solve().
    const Eigen::VectorXd& solve();

private:
    void assemble();

    std::vector<Block> diagonal_;
    std::vector<Block> below_diagonal_;
    Eigen::VectorXd rhs_;
    Eigen::VectorXd solution_;

    // lower triangle, compressed by columns; the previous pattern tells whether the analysis can be reused
    std::vector<int> column_starts_, rows_;
    std::vector<int> analyzed_column_starts_, analyzed_rows_;
    std::vector<double> values_;
    Eigen::SparseMatrix<double> matrix_;
    Eigen::SimplicialCholesky<Eigen::SparseMatrix<double>, Eigen::Lower> cholesky_;
};
