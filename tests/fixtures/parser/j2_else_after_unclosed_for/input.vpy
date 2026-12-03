module top;
{% for k in range(1): %}
{%     if k == 1: %}
{%         for j in range(2): %}
wire x{{ j }};
{%     else: %}
wire y;
{%     endif %}
wire z;
{% endfor %}
endmodule
