module top;
{% for i in range(2): %}
{%     if i == 0: %}
wire first;
{%     # end if %}
{% endfor %}
wire after;
endmodule
