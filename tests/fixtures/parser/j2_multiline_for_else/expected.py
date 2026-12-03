# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
for i in range(2):
# line 3 "INPUT"
    for _j in range(i):
        pass
    else:
# line 6 "INPUT"
        self.emit(f"wire e{ i };")
# line 7 "INPUT"
    # endfor
# line 8 "INPUT"
    self.emit(f"wire m{ i };")
# line 9 "INPUT"
# endfor
# line 10 "INPUT"
self.emit("endmodule")

