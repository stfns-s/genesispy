# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    x = (i +
            1)
# line 5 "INPUT"
    self.emit(f"wire a{ x };")
# line 6 "INPUT"
# endfor
# line 7 "INPUT"
self.emit("endmodule")
