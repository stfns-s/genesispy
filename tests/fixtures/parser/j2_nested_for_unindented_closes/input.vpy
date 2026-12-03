module top;
{% for i in range(2): %}
{%     for j in range(2): %}
wire w{{ i }}{{ j }};
{% endfor %}
wire m{{ i }};
{% endfor %}
endmodule
