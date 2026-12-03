{% W = 4  # don't change %}
module top;
wire [{{ W-1 }}:0] a = 4'b0;
{% for i in range(2): %}
wire w{{ i }};
{% endfor %}
endmodule
