# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    if i == 0:
# line 4 "INPUT"
        self.emit("wire a;")
# line 5 "INPUT"
    # endif
# line 6 "INPUT"
    self.emit(f"wire b{ i };")
# line 7 "INPUT"
# endfor
# line 8 "INPUT"
self.emit("endmodule")
