module top;
{% for i in range(2): %}
wire a{{ i }};
{% # note %}
{% endfor %}
endmodule
