# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
try:
# line 3 "INPUT"
    for k in range(2):
# line 4 "INPUT"
        self.emit(f"wire z{ k };")
# line 5 "INPUT"
    try:
        pass
    except ValueError:
# line 8 "INPUT"
        self.emit(f"wire e{ k };")
# line 9 "INPUT"
    # end try
# line 10 "INPUT"
    self.emit(f"wire c{ k };")
# line 11 "INPUT"
except RuntimeError:
# line 12 "INPUT"
    self.emit("wire x;")
# line 13 "INPUT"
# end try
# line 14 "INPUT"
self.emit("endmodule")

