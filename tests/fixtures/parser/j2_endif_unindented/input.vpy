module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire a;
{% endif %}
wire b{{ i }};
{% endfor %}
endmodule
