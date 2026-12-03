# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for k in range(1):
# line 3 "INPUT"
    if k == 1:
# line 4 "INPUT"
        for j in range(2):
# line 5 "INPUT"
            self.emit(f"wire x{ j };")
# line 6 "INPUT"
    else:
# line 7 "INPUT"
        self.emit("wire y;")
# line 8 "INPUT"
    # endif
# line 9 "INPUT"
    self.emit("wire z;")
# line 10 "INPUT"
# endfor
# line 11 "INPUT"
self.emit("endmodule")
