# line 1 "INPUT"
W = 4  # don't change
# line 2 "INPUT"
self.emit("module top;")
# line 3 "INPUT"
self.emit(f"wire [{ W-1 }:0] a = 4'b0;")
# line 4 "INPUT"
for i in range(2):
# line 5 "INPUT"
    self.emit(f"wire w{ i };")
# line 6 "INPUT"
# endfor
# line 7 "INPUT"
self.emit("endmodule")
