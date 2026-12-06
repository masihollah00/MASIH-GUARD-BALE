import unittest

from games import _four_winner


class FourInARowTests(unittest.TestCase):
    def test_horizontal_win(self):
        board = [""] * 42
        for col in range(4):
            board[5 * 7 + col] = "🟡"
        self.assertTrue(_four_winner(board, "🟡"))

    def test_vertical_win(self):
        board = [""] * 42
        for row in range(2, 6):
            board[row * 7 + 3] = "🔴"
        self.assertTrue(_four_winner(board, "🔴"))

    def test_diagonal_down_right_win(self):
        board = [""] * 42
        for step in range(4):
            board[(step + 1) * 7 + step] = "🟡"
        self.assertTrue(_four_winner(board, "🟡"))

    def test_no_false_positive(self):
        board = [""] * 42
        for col in range(3):
            board[5 * 7 + col] = "🟡"
        self.assertFalse(_four_winner(board, "🟡"))


if __name__ == "__main__":
    unittest.main()
