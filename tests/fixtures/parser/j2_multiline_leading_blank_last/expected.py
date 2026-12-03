# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    self.emit(f"wire a{ i };")
# line 4 "INPUT"

    x = i

# line 7 "INPUT"
# endfor
# line 8 "INPUT"
self.emit("wire after;")
# line 9 "INPUT"
self.emit("endmodule")
