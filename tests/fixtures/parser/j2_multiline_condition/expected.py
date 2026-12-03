# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    if (i ==
        0):
# line 5 "INPUT"
        self.emit(f"wire z{ i };")
# line 6 "INPUT"
    # endif
# line 7 "INPUT"
    self.emit(f"wire m{ i };")
# line 8 "INPUT"
# endfor
# line 9 "INPUT"
self.emit("endmodule")

