# line 1 "INPUT"
self.emit("module top;")
# line 2 "INPUT"
i = 0
# line 3 "INPUT"
while i < 2:
# line 4 "INPUT"
    n = 0
    while n < i:
        n += 1
    else:
# line 8 "INPUT"
        self.emit(f"wire e{ i };")
# line 9 "INPUT"
    # endwhile
# line 10 "INPUT"
    self.emit(f"wire m{ i };")
# line 11 "INPUT"
    i += 1
# line 12 "INPUT"
# endwhile
# line 13 "INPUT"
self.emit("endmodule")

